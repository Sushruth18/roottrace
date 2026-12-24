// Run from frontend/: node --test "src/**/*.test.mjs"
// The landing page's stylesheet and colours, read from the sources as motion.test.mjs does: jsdom has no
// layout, animation or media queries to watch.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')
const css = read('./landing.css')
const index = read('../../index.css')
const reduced = css.slice(css.indexOf('@media (prefers-reduced-motion: reduce)'))

test('reduced motion: nothing shakes or moves, and the button shows its end state at once', () => {
  // transition: none also drops the delays, which the app-wide rule (0.01ms durations) would leave running.
  assert.match(reduced, /\.rt-land \* \{\s*animation: none !important;\s*transition: none !important;\s*\}/)
})

test('reduced motion: the crack is fully lit, whatever the scroll handler writes', () => {
  assert.match(reduced, /\.land-crack-lit \{\s*clip-path: none !important;/)
})

test('nothing is sticky or fixed', () => {
  assert.doesNotMatch(css, /position:\s*(sticky|fixed)/)
})

test('the palette is only in index.css: one value per token, none for night, no hex anywhere else', () => {
  const night = index.slice(index.indexOf('\n.dark {'), index.indexOf('}', index.indexOf('\n.dark {')))
  assert.doesNotMatch(night, /--rt-land-/)
  const defined = [...index.matchAll(/^\s*(--rt-land-[\w-]+):/gm)].map((m) => m[1])
  assert.equal(new Set(defined).size, defined.length)

  const files = readdirSync(new URL('.', import.meta.url)).filter((f) => !f.includes('.test.')).map((f) => `./${f}`)
  const used = new Set()
  for (const file of [...files, '../../pages/LandingPage.tsx']) {
    const source = read(file)
    assert.doesNotMatch(source, /#[0-9a-f]{3,8}\b(?!-)|rgba?\(|hsla?\(|oklch\(/i, `${file} has a raw colour`)
    for (const [name] of source.matchAll(/--rt-land-[\w-]+/g)) used.add(name)
  }
  assert.deepEqual([...used].sort(), [...defined].sort())
})
