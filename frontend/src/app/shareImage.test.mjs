// Run from frontend/: node --test "src/**/*.test.mjs"
// The share image index.html points at (og:image) exists and is the 1200×630 size it declares.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'

test('public/share.png is a 1200×630 PNG', () => {
  const png = fs.readFileSync(new URL('../../public/share.png', import.meta.url))
  assert.equal(png.subarray(1, 4).toString('ascii'), 'PNG')
  assert.equal(png.readUInt32BE(16), 1200)
  assert.equal(png.readUInt32BE(20), 630)
})
