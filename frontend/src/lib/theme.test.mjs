// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'

import { ssrTestServer } from '../components/incident/ssrTestServer.mjs'

let server
let theme

before(async () => {
  server = await ssrTestServer()
  theme = await server.ssrLoadModule('/src/lib/theme.ts')
})
after(() => server.close())

// Fakes for the three browser APIs the theme touches, shaped like the real ones.
function fakeStorage(initial = {}) {
  const items = new Map(Object.entries(initial))
  return {
    items,
    getItem: (key) => (items.has(key) ? items.get(key) : null),
    setItem: (key, value) => void items.set(key, String(value)),
  }
}

/** A MediaQueryList for (prefers-color-scheme: dark) whose answer the test can flip. */
function fakeDarkQuery(dark) {
  const listeners = new Set()
  return {
    get matches() {
      return dark
    },
    addEventListener: (type, fn) => type === 'change' && listeners.add(fn),
    removeEventListener: (type, fn) => type === 'change' && listeners.delete(fn),
    get listenerCount() {
      return listeners.size
    },
    flip(next) {
      dark = next
      for (const fn of listeners) fn({ matches: next })
    },
  }
}

function fakeRoot() {
  const classes = new Set()
  return {
    classes,
    style: {},
    classList: {
      add: (...names) => names.forEach((n) => classes.add(n)),
      remove: (...names) => names.forEach((n) => classes.delete(n)),
      contains: (n) => classes.has(n),
    },
  }
}

function setup({ stored, dark = false } = {}) {
  const storage = fakeStorage(stored === undefined ? {} : { 'roottrace-theme': stored })
  const query = fakeDarkQuery(dark)
  const root = fakeRoot()
  const controller = theme.createThemeController({ storage, darkQuery: query, root })
  return { storage, query, root, controller }
}

test('with nothing stored the theme is light, even when the OS prefers dark', () => {
  const { controller, root } = setup({ dark: true })
  assert.equal(controller.getTheme(), 'light')
  assert.deepEqual([...root.classes], ['light'])
  assert.equal(root.style.colorScheme, 'light')
})

test('a stored "dark" is used on load', () => {
  const { controller, root } = setup({ stored: 'dark' })
  assert.equal(controller.getTheme(), 'dark')
  assert.deepEqual([...root.classes], ['dark'])
  assert.equal(root.style.colorScheme, 'dark')
})

test('a stored value that is not a theme falls back to light', () => {
  const { controller, root } = setup({ stored: 'vite-ui-dark', dark: true })
  assert.equal(controller.getTheme(), 'light')
  assert.deepEqual([...root.classes], ['light'])
})

test('choosing a theme stores it under roottrace-theme and applies it', () => {
  const { controller, root, storage } = setup()
  controller.setTheme('dark')
  assert.equal(storage.items.get('roottrace-theme'), 'dark')
  assert.equal(controller.getTheme(), 'dark')
  assert.deepEqual([...root.classes], ['dark'])
  assert.equal(root.style.colorScheme, 'dark')
})

test('System resolves to the OS preference', () => {
  const dark = setup({ stored: 'system', dark: true })
  assert.equal(dark.controller.getTheme(), 'system')
  assert.deepEqual([...dark.root.classes], ['dark'])
  assert.equal(dark.root.style.colorScheme, 'dark')

  const light = setup({ stored: 'system', dark: false })
  assert.deepEqual([...light.root.classes], ['light'])
  assert.equal(light.root.style.colorScheme, 'light')
})

test('on System, an OS switch while the page is open is followed', () => {
  const { controller, root, query } = setup({ stored: 'system', dark: false })
  const seen = []
  controller.subscribe(() => seen.push(controller.getResolvedTheme()))
  query.flip(true)
  assert.deepEqual([...root.classes], ['dark'])
  query.flip(false)
  assert.deepEqual([...root.classes], ['light'])
  assert.deepEqual(seen, ['dark', 'light'])
})

test('after leaving System for Light, an OS switch to dark is ignored', () => {
  const { controller, root, query } = setup({ stored: 'system', dark: true })
  controller.subscribe(() => {})
  controller.setTheme('light')
  query.flip(true)
  assert.deepEqual([...root.classes], ['light'])
})

test('blocked storage (getItem and setItem throw) still gives light, and switching still works', () => {
  const blocked = {
    getItem() {
      throw new DOMException('The operation is insecure.', 'SecurityError')
    },
    setItem() {
      throw new DOMException('The operation is insecure.', 'SecurityError')
    },
  }
  const root = fakeRoot()
  const controller = theme.createThemeController({ storage: blocked, darkQuery: fakeDarkQuery(true), root })
  assert.equal(controller.getTheme(), 'light')
  controller.setTheme('dark')
  assert.deepEqual([...root.classes], ['dark'])
})

/**
 * StrictMode runs the useState initializer twice: two controllers share one page, one OS query and
 * one stored value, but React keeps (and subscribes to) only one of them.
 */
function strictModePair({ stored, dark = false }) {
  const storage = fakeStorage({ 'roottrace-theme': stored })
  const query = fakeDarkQuery(dark)
  const root = fakeRoot()
  const make = () => theme.createThemeController({ storage, darkQuery: query, root })
  return { pair: [make(), make()], query, root }
}

for (const [which, index] of [['first', 0], ['second', 1]]) {
  test(`StrictMode, ${which} controller kept: System saved, pick Light, OS switches to dark, page stays light`, () => {
    const { pair, query, root } = strictModePair({ stored: 'system', dark: false })
    const kept = pair[index]
    kept.subscribe(() => {})
    kept.setTheme('light')
    query.flip(true)
    assert.deepEqual([...root.classes], ['light'])
    assert.equal(root.style.colorScheme, 'light')
  })
}

test('the OS listener exists only while something is subscribed', () => {
  const { controller, root, query } = setup({ stored: 'system', dark: false })
  assert.equal(query.listenerCount, 0)

  const first = controller.subscribe(() => {})
  const second = controller.subscribe(() => {})
  assert.equal(query.listenerCount, 1)

  first()
  assert.equal(query.listenerCount, 1)
  second()
  assert.equal(query.listenerCount, 0)

  query.flip(true)
  assert.deepEqual([...root.classes], ['light'])
})

test('on System, an OS switch made while nothing was subscribed is applied on subscribe', () => {
  const { controller, root, query } = setup({ stored: 'system', dark: false })
  query.flip(true)
  controller.subscribe(() => {})
  assert.deepEqual([...root.classes], ['dark'])
})
