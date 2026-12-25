import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8')
const block = css.match(/@utility type-display \{([^}]*)\}/)?.[1] ?? ''
const size = block.match(/font-size:\s*([^;]+);/)?.[1].trim() ?? ''

test('the answer\'s service name follows its own column, so the longest name fits a phone and stops at 120px', () => {
  const m = size.match(/^clamp\(\s*(\d+)px\s*,\s*([\d.]+)cqi\s*,\s*120px\s*\)$/)
  assert.ok(m, `font-size should be clamp(<min>px, <n>cqi, 120px), got "${size}"`)
  const [, minPx, share] = m
  // "inventory", the widest name, is 4.97 times its size in this cut (measured in Chrome).
  assert.ok((Number(share) / 100) * 4.97 <= 1, `${share}% of the column is too large for "inventory"`)
  assert.ok(Number(minPx) >= 32 && Number(minPx) * 4.97 <= 280, 'the smallest size fits a 320px phone')
})
