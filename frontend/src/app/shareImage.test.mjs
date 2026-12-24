// Run from frontend/: node --test "src/**/*.test.mjs"
// The share image index.html points at (og:image) exists and is the 1200×630 size it declares, and its source
// uses the landing page's own colours and crack.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'

test('public/share.png is a 1200×630 PNG', () => {
  const png = fs.readFileSync(new URL('../../public/share.png', import.meta.url))
  assert.equal(png.subarray(1, 4).toString('ascii'), 'PNG')
  assert.equal(png.readUInt32BE(16), 1200)
  assert.equal(png.readUInt32BE(20), 630)
})

const read = (path) => fs.readFileSync(new URL(path, import.meta.url), 'utf8')

test('scripts/share-image.html copies only the landing page tokens, and the page’s own crack', () => {
  const source = read('../../scripts/share-image.html')
  const tokens = new Set([...read('../index.css').matchAll(/--rt-land-[\w-]+: (#[0-9a-f]{6});/g)].map((m) => m[1]))
  const used = [...source.matchAll(/#[0-9a-f]{6}\b/gi)].map((m) => m[0].toLowerCase())
  assert.ok(used.length > 5)
  for (const hex of used) assert.ok(tokens.has(hex), `${hex} is not a --rt-land- token`)
  const paths = read('../components/landing/crackPaths.ts')
  for (const name of ['END_CRACK', 'END_STAR']) {
    const path = new RegExp(`${name} = '([^']+)'`).exec(paths)[1]
    assert.ok(source.includes(path), `${name} differs`)
  }
})
