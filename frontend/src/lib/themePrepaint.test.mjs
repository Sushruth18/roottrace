// Run from frontend/: node --test "src/**/*.test.mjs"
// The inline script in index.html sets the theme class before the first paint. It runs
// here against fake browser APIs, so its decision can't drift from src/lib/theme.ts.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

const html = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')
const match = html.match(/<script data-theme-prepaint>([\s\S]*?)<\/script>/)

function firstPaint({ stored, dark = false, blocked = false } = {}) {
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
  const matchMedia = (q) => ({ matches: q === '(prefers-color-scheme: dark)' && dark })
  vm.runInNewContext(match[1], { document: { documentElement }, localStorage, matchMedia })
  return { classes: [...classes], colorScheme: documentElement.style.colorScheme }
}

test('first paint is light when nothing is stored, even if the OS prefers dark', () => {
  assert.deepEqual(firstPaint({ dark: true }), { classes: ['light'], colorScheme: 'light' })
})

test('first paint uses a stored theme, and ignores a value that is not a theme', () => {
  assert.deepEqual(firstPaint({ stored: 'dark' }), { classes: ['dark'], colorScheme: 'dark' })
  assert.deepEqual(firstPaint({ stored: 'light', dark: true }), { classes: ['light'], colorScheme: 'light' })
  assert.deepEqual(firstPaint({ stored: 'midnight', dark: true }), { classes: ['light'], colorScheme: 'light' })
})

test('first paint on System follows the OS preference', () => {
  assert.deepEqual(firstPaint({ stored: 'system', dark: true }), { classes: ['dark'], colorScheme: 'dark' })
  assert.deepEqual(firstPaint({ stored: 'system', dark: false }), { classes: ['light'], colorScheme: 'light' })
})

test('first paint with blocked storage is still light', () => {
  assert.deepEqual(firstPaint({ blocked: true, dark: true }), { classes: ['light'], colorScheme: 'light' })
})
