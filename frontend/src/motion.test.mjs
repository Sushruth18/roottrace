// Run from frontend/: node --test "src/**/*.test.mjs"
// Motion uses the DESIGN.md tokens (Motion section), defined once in index.css. These read the sources, as
// Board.test.mjs does for index.css: there is no layout or animation to watch outside a browser.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { test } from 'node:test'

const root = path.dirname(new URL(import.meta.url).pathname)
const css = readFileSync(path.join(root, 'index.css'), 'utf8')

/** The declarations of the first rule whose selector is exactly `selector`. */
function rule(selector) {
  const at = css.indexOf(`${selector} {`)
  assert.ok(at >= 0, `no rule for ${selector}`)
  return css.slice(css.indexOf('{', at) + 1, css.indexOf('}', at))
}

function sources(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name)
    if (statSync(full).isDirectory()) return sources(full)
    return /\.(ts|tsx)$/.test(name) && !/\.test\./.test(name) ? [full] : []
  })
}

test('the alert rows land over --rt-dur-fade', () => {
  assert.match(rule('.rt-row-in'), /animation:\s*rt-row-in var\(--rt-dur-fade\) var\(--rt-ease-out\)/)
})

test('the trust line closes after the answer has landed, once, and not with reduced motion', () => {
  assert.match(
    rule('.rt-trust-close'),
    /animation:\s*rt-trust-close var\(--rt-dur-land\) var\(--rt-ease-in-out\) var\(--rt-dur-land\) backwards/,
  )
  const reduced = css.slice(css.lastIndexOf('.rt-row-in,\n  .rt-trust-close'))
  assert.match(reduced, /^\.rt-row-in,\s*\.rt-trust-close \{\s*animation: none;/)
})

test('the investigating block and the answer cross-fade early, so no text shows twice during the morph', () => {
  assert.match(css, /--rt-dur-swap:\s*200ms/)
  const fade = rule('::view-transition-old(rt-answer),\n::view-transition-new(rt-answer)')
  assert.match(fade, /animation-duration:\s*var\(--rt-dur-swap\)/)
  assert.match(fade, /animation-timing-function:\s*var\(--rt-ease-out\)/)
})

test('the alerts and the ground picture cross-fade as early, so their text never shows twice either', () => {
  const fade = rule('::view-transition-old(rt-storm),\n::view-transition-new(rt-storm)')
  assert.match(fade, /animation-duration:\s*var\(--rt-dur-swap\)/)
  assert.match(fade, /animation-timing-function:\s*var\(--rt-ease-out\)/)
})

test("the trust line's dashes close over the land duration, easing in and out", () => {
  assert.match(rule('.rt-trust-line'), /stroke-dasharray var\(--rt-dur-land\) var\(--rt-ease-in-out\)/)
})

test('the dialog and its overlay enter and leave on --rt-ease-out', () => {
  const dialog = readFileSync(path.join(root, 'components/ui/dialog.tsx'), 'utf8')
  const animated = dialog.split('\n').filter((line) => line.includes('data-open:animate-in'))
  assert.equal(animated.length, 2)
  for (const line of animated) assert.ok(line.includes('ease-(--rt-ease-out)'), line.trim())
})

test('no component writes a raw curve or a built-in Tailwind easing', () => {
  const offenders = sources(root).filter((file) => {
    const text = readFileSync(file, 'utf8')
    return /cubic-bezier\(/.test(text) || /(^|[\s"'`:])ease-(out|in|in-out|linear)(?=[\s"'`]|$)/m.test(text)
  })
  assert.deepEqual(
    offenders.map((file) => path.relative(root, file)),
    [],
  )
})
