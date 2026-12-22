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

function setup({ stored } = {}) {
  const storage = fakeStorage(stored === undefined ? {} : { 'roottrace-theme': stored })
  const root = fakeRoot()
  const controller = theme.createThemeController({ storage, root })
  return { storage, root, controller }
}

test('with nothing stored the theme is light', () => {
  const { controller, root } = setup()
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
  const { controller, root } = setup({ stored: 'vite-ui-dark' })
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

test('a saved "system" from an older version loads as light', () => {
  const { controller, root } = setup({ stored: 'system' })
  assert.equal(controller.getTheme(), 'light')
  assert.deepEqual([...root.classes], ['light'])
  assert.equal(root.style.colorScheme, 'light')
})

test('the controller has no System and no OS lookup', () => {
  const { controller } = setup()
  assert.equal(controller.getResolvedTheme, undefined)
  // It needs no media query to be built at all.
  assert.doesNotThrow(() => theme.createThemeController({ storage: fakeStorage(), root: fakeRoot() }))
})

test('toggling flips between light and dark, and each choice is stored', () => {
  const { controller, root, storage } = setup()
  const seen = []
  controller.subscribe(() => seen.push(controller.getTheme()))
  controller.setTheme('dark')
  controller.setTheme('light')
  assert.deepEqual(seen, ['dark', 'light'])
  assert.equal(storage.items.get('roottrace-theme'), 'light')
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
  const controller = theme.createThemeController({ storage: blocked, root })
  assert.equal(controller.getTheme(), 'light')
  controller.setTheme('dark')
  assert.deepEqual([...root.classes], ['dark'])
})
