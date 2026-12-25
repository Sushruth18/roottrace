// The street look's rules that live in CSS, checked on the source.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

const here = new URL('.', import.meta.url)
const css = readFileSync(new URL('street.css', here), 'utf8')
const files = readdirSync(here).filter((name) => /\.(css|tsx?)$/.test(name))

test('colours come from the tokens: no hex in the street components', () => {
  for (const name of files) {
    assert.doesNotMatch(readFileSync(new URL(name, here), 'utf8'), /#[0-9a-f]{3,8}\b/i, name)
  }
})

test('no gradients, glows or endless motion', () => {
  assert.doesNotMatch(css, /gradient|box-shadow|text-shadow|blur\(|infinite/)
})

test('with reduced motion nothing shakes and nothing slides', () => {
  const start = css.indexOf('@media (prefers-reduced-motion: reduce)')
  assert.ok(start > 0)
  const block = css.slice(start, css.indexOf('\n}\n', start))
  assert.match(block, /\.street-shake \{\s*animation: none;/)
  assert.match(block, /\.street-building,\s*\.street-crack,\s*\.ground-break \{\s*transition: none;/)
  assert.match(block, /\.street-stage,\s*\.street-arrives \.street-card \{\s*transition: none;/)
  assert.match(block, /\.mend-scene,\s*\.mend-half,\s*\.mend-broken,\s*\.mend-open,\s*\.mend-crack \{\s*transition: none;/)
  // Every moving part is one of those.
  const moving = [...css.slice(0, start).matchAll(/^((?:\.[\w-]+,\s)*\.[\w-]+) \{[^}]*\b(?:transition|animation):/gm)].flatMap((m) => m[1].split(/,\s/))
  assert.deepEqual(moving.sort(), [
    '.ground-break', '.mend-broken', '.mend-crack', '.mend-half', '.mend-open', '.mend-scene',
    '.street-building', '.street-crack', '.street-shake', '.street-stage',
  ])
})

test('a crack waits for its building: it opens as the shake starts, and only the first time', () => {
  assert.match(css, /\.street-shake \{\s*animation: street-shake 550ms linear calc\(500ms \+ var\(--late, 0ms\)\) 3;/)
  assert.match(css, /\.street-crack\[data-first\] \{\s*transition-delay: calc\(500ms \+ var\(--late, 0ms\)\);/)
  assert.match(css, /@starting-style \{\s*\.street-crack\[data-first\] \{\s*clip-path: inset\(0 0 100% 0\);/)
})

test('no text under 13px', () => {
  for (const [, px] of css.matchAll(/font-size: (\d+)px/g)) assert.ok(Number(px) >= 13, `${px}px`)
})
