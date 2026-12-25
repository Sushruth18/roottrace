// Run from frontend/: node --test "src/**/*.test.mjs"
// The landing page's stylesheet and colours, read from the sources as motion.test.mjs does: jsdom has no
// layout, animation or media queries to watch.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')
const css = read('./landing.css')
const index = read('../../index.css')
/** The page and everything it draws with. */
const sources = [
  ...readdirSync(new URL('.', import.meta.url)).filter((f) => !f.includes('.test.')).map((f) => `./${f}`),
  '../../pages/LandingPage.tsx',
]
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

test('nothing loops: every animation ends within 5 seconds, its delay included', () => {
  assert.doesNotMatch(css, /infinite/)
  const animations = [...css.matchAll(/\banimation: ([^;]+);/g)].map((m) => m[1]).filter((v) => !v.startsWith('none'))
  assert.equal(animations.length, 2) // the shop's shake and the star's beat
  assert.doesNotMatch(css, /animation-(name|duration|iteration-count|delay)/)
  for (const value of animations) {
    const [duration, delay = 0] = [...value.matchAll(/([\d.]+)(ms|s)\b/g)].map(([, n, unit]) => n * (unit === 's' ? 1000 : 1))
    const times = Number(/ (\d+)$/.exec(value)?.[1] ?? 1)
    assert.ok(delay + duration * times <= 5000, `"${value}" runs for ${delay + duration * times} ms`)
  }
  for (const file of sources) assert.doesNotMatch(read(file), /animate-|\.animate\(|setInterval/, `${file} animates outside landing.css`)
})

test('the star beats twice', () => {
  assert.match(css, /\.land-star\[data-beat\] \.land-throb \{\s*animation: land-throb 1\.1s var\(--rt-ease-in-out\) 2;/)
})

test('links down the page scroll there, and jump with reduced motion', () => {
  assert.match(css, /@media \(prefers-reduced-motion: no-preference\) \{\s*html:has\(\.rt-land\) \{\s*scroll-behavior: smooth;/)
  assert.equal(css.match(/scroll-behavior/g).length, 1)
})

test('"Approve the fix" waits for the crack; "Break it again" waits for nothing', () => {
  for (const [, selector, value] of css.matchAll(/^([^\n{}]*(?:land-half|land-scene|land-shop-broken|land-shop-open)[^\n{}]*) \{[^}]*?transition: ([^;]+);/gm)) {
    const times = value.match(/[\d.]+m?s\b/g)
    assert.equal(times.length, selector.includes("[data-closed='true']") ? 2 : 1, `${selector}: ${value}`)
    if (times.length === 1) assert.equal(times[0], '300ms', selector)
  }
  assert.match(css, /\.land-end-crack \{[^}]*transition: clip-path 300ms/)
  assert.match(css, /\.land-end\[data-closed='true'\] \.land-end-crack \{[^}]*transition: clip-path 1\.3s var\(--rt-ease-in-out\)/)
})

test('an opened record eases in', () => {
  assert.match(css, /\.land-record-body \{[^}]*transition:\s*opacity 200ms var\(--rt-ease-out\),\s*transform 200ms var\(--rt-ease-out\);/)
  assert.match(css, /@starting-style \{\s*\.land-record-body \{\s*opacity: 0;\s*transform: translateY\(-4px\);/)
})

/** The --rt-land-* names a block of index.css defines, for each block that opens with `selector`. */
function defined(selector) {
  return index
    .split(`\n${selector} {`)
    .slice(1)
    .flatMap((rest) => [...rest.slice(0, rest.indexOf('\n}')).matchAll(/^\s*(--rt-land-[\w-]+):/gm)].map((m) => m[1]))
}

test('the palette is only in index.css: a night value for each light one, one value for the drawings, no hex elsewhere', () => {
  const light = defined(':root,\n.light')
  const night = defined('.dark')
  const fixed = defined(':root')
  assert.ok(light.length > 10 && fixed.length > 5)
  assert.deepEqual([...night].sort(), [...light].sort())
  const all = [...light, ...fixed]
  assert.equal(new Set(all).size, all.length)

  const used = new Set()
  for (const file of sources) {
    const source = read(file)
    assert.doesNotMatch(source, /#[0-9a-f]{3,8}\b(?!-)|rgba?\(|hsla?\(|oklch\(/i, `${file} has a raw colour`)
    for (const [name] of source.matchAll(/--rt-land-[\w-]+/g)) used.add(name)
  }
  assert.deepEqual([...used].sort(), [...all].sort())
})

test('a stored record is drawn character by character', () => {
  assert.match(css, /\.land-record-stored \{[^}]*font-variant-ligatures: none/)
})

test('the page follows the theme: nothing pins it to light', () => {
  assert.doesNotMatch(css, /color-scheme/)
})

test('INC-0017 and its second round are gone from the page and its facts', () => {
  const facts = readdirSync(new URL('../../landing/', import.meta.url))
  assert.ok(facts.includes('inc0030.ts') && !facts.includes('inc0017.ts'))
  const files = [...sources, ...facts.map((f) => `../../landing/${f}`), '../../../scripts/share-image.html']
  for (const file of files) assert.doesNotMatch(read(file), /INC-?0?0?1[78]|inc001[78]|277d1cde|secondIncident/i, file)
})
