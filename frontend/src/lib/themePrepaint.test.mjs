// Run from frontend/: node --test "src/**/*.test.mjs"
// The inline script in index.html sets the theme class before the first paint. It runs
// here against fake browser APIs, so its decision can't drift from src/lib/theme.ts.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

const html = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')
const match = html.match(/<script data-theme-prepaint>([\s\S]*?)<\/script>/)

function firstPaint({ stored, blocked = false } = {}) {
  assert.ok(match, 'index.html has a <script data-theme-prepaint> in <head>')
  const classes = new Set()
  const documentElement = {
    style: {},
    classList: {
      add: (...n) => n.forEach((c) => classes.add(c)),
      remove: (...n) => n.forEach((c) => classes.delete(c)),
    },
  }
  const localStorage = {
    getItem(key) {
      if (blocked) throw new Error('SecurityError')
      return key === 'roottrace-theme' && stored !== undefined ? stored : null
    },
  }
  // The OS preference is never consulted: asking for it fails the test.
  const matchMedia = () => {
    throw new Error('the pre-paint script must not read the OS colour scheme')
  }
  vm.runInNewContext(match[1], { document: { documentElement }, localStorage, matchMedia })
  return { classes: [...classes], colorScheme: documentElement.style.colorScheme }
}

test('first paint is light when nothing is stored', () => {
  assert.deepEqual(firstPaint(), { classes: ['light'], colorScheme: 'light' })
})

test('first paint uses a stored theme, and ignores a value that is not a theme', () => {
  assert.deepEqual(firstPaint({ stored: 'dark' }), { classes: ['dark'], colorScheme: 'dark' })
  assert.deepEqual(firstPaint({ stored: 'light' }), { classes: ['light'], colorScheme: 'light' })
  assert.deepEqual(firstPaint({ stored: 'midnight' }), { classes: ['light'], colorScheme: 'light' })
})

test('a saved "system" from an older version paints light, even when the OS prefers dark', () => {
  assert.deepEqual(firstPaint({ stored: 'system' }), { classes: ['light'], colorScheme: 'light' })
})

test('first paint with blocked storage is still light', () => {
  assert.deepEqual(firstPaint({ blocked: true }), { classes: ['light'], colorScheme: 'light' })
})
