// Run from frontend/: node --test "src/**/*.test.mjs"
// The app screenshots on the landing page: each theme at 1x and 2x, the 2x exactly twice the 1x, and small.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'

/** Width and height of a WebP (simple lossy, lossless or extended). */
function webpSize(buf) {
  assert.equal(buf.subarray(0, 4).toString('ascii'), 'RIFF')
  assert.equal(buf.subarray(8, 12).toString('ascii'), 'WEBP')
  const chunk = buf.subarray(12, 16).toString('ascii')
  if (chunk === 'VP8 ') return [buf.readUInt16LE(26) & 0x3fff, buf.readUInt16LE(28) & 0x3fff]
  if (chunk === 'VP8L') {
    const b = buf.readUInt32LE(21)
    return [(b & 0x3fff) + 1, ((b >> 14) & 0x3fff) + 1]
  }
  if (chunk === 'VP8X') return [buf.readUIntLE(24, 3) + 1, buf.readUIntLE(27, 3) + 1]
  throw new Error(`unknown WebP chunk ${chunk}`)
}

for (const theme of ['light', 'dark']) {
  test(`the ${theme} answer screenshot comes at 1x and 2x, under 120 kB each`, () => {
    const read = (name) => fs.readFileSync(new URL(`./assets/${name}`, import.meta.url))
    const one = read(`answer-${theme}.webp`)
    const two = read(`answer-${theme}@2x.webp`)
    const [w, h] = webpSize(one)
    assert.deepEqual(webpSize(two), [w * 2, h * 2])
    assert.ok(one.length < 120_000, `1x is ${one.length} bytes`)
    assert.ok(two.length < 120_000, `2x is ${two.length} bytes`)
  })
}
