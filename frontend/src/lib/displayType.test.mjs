import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8')
const block = css.match(/@utility type-display \{([^}]*)\}/)?.[1] ?? ''
const size = block.match(/font-size:\s*([^;]+);/)?.[1].trim() ?? ''

test('display size keeps 64px on wide screens but shrinks so the longest service name fits a phone', () => {
  // DESIGN.md: display is 64px. At 390px a 64px "inventory" in the wide cut broke mid-word.
  const m = size.match(/^clamp\(\s*(\d+)px\s*,\s*([\d.]+)vw\s*,\s*64px\s*\)$/)
  assert.ok(m, `font-size should be clamp(<min>px, <n>vw, 64px), got "${size}"`)
  const [, minPx, vw] = m
  const at390 = Math.max(Number(minPx), Math.min(64, (Number(vw) / 100) * 390))
  assert.ok(at390 <= 48, `at 390px the display size is ${at390}px, "inventory" needs 48px or less`)
  assert.ok(Number(minPx) >= 32, 'never below 32px')
})
