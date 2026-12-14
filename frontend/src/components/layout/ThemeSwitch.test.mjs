// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from '../incident/ssrTestServer.mjs'

let server
let mods

before(async () => {
  server = await ssrTestServer()
  mods = {
    theme: await server.ssrLoadModule('/src/lib/theme.ts'),
    provider: await server.ssrLoadModule('/src/components/layout/ThemeProvider.tsx'),
    sw: await server.ssrLoadModule('/src/components/layout/ThemeSwitch.tsx'),
  }
})
after(() => server.close())

function renderWithStored(stored) {
  const controller = mods.theme.createThemeController({
    storage: { getItem: () => stored, setItem: () => {} },
    darkQuery: { matches: false, addEventListener: () => {} },
    root: { classList: { add() {}, remove() {} }, style: {} },
  })
  return renderToStaticMarkup(
    createElement(mods.provider.ThemeProvider, { controller }, createElement(mods.sw.ThemeSwitch)),
  )
}

const checkedValues = (html) => [...html.matchAll(/<input[^>]*value="(\w+)"[^>]*>/g)].filter((m) => /checked/.test(m[0])).map((m) => m[1])

test('the switch offers Light, Dark and System under a "Theme" legend', () => {
  const html = renderWithStored(null)
  assert.match(html, /<legend[^>]*>Theme<\/legend>/)
  // A radio's accessible name is its label's text. It must survive the icons-only layout on phones.
  const names = [...html.matchAll(/<label[^>]*>(.*?)<\/label>/g)].map((m) => m[1].replace(/<[^>]+>/g, ''))
  assert.deepEqual(names, ['Light', 'Dark', 'System'])
})

test('the switch marks the current choice: light by default, the stored one otherwise', () => {
  assert.deepEqual(checkedValues(renderWithStored(null)), ['light'])
  assert.deepEqual(checkedValues(renderWithStored('system')), ['system'])
})
