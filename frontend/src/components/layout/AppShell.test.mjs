// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'

import { ssrTestServer } from '../incident/ssrTestServer.mjs'

let server
let mods

before(async () => {
  server = await ssrTestServer()
  mods = {
    theme: await server.ssrLoadModule('/src/lib/theme.ts'),
    provider: await server.ssrLoadModule('/src/components/layout/ThemeProvider.tsx'),
    shell: await server.ssrLoadModule('/src/components/layout/AppShell.tsx'),
    focus: await server.ssrLoadModule('/src/lib/focusUntilBlur.ts'),
  }
})
after(() => server.close())

test('main is not focusable at rest, so a mouse click cannot put a ring round the whole page', () => {
  const controller = mods.theme.createThemeController({
    storage: { getItem: () => null, setItem: () => {} },
    darkQuery: { matches: false, addEventListener: () => {}, removeEventListener: () => {} },
    root: { classList: { add() {}, remove() {} }, style: {} },
  })
  const html = renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(
        mods.provider.ThemeProvider,
        { controller },
        createElement(MemoryRouter, null, createElement(mods.shell.AppShell)),
      ),
    ),
  )
  const main = html.match(/<main[^>]*>/)[0]
  assert.match(main, /id="main-content"/)
  assert.doesNotMatch(main, /tabindex/i)
})

test('the skip link makes its target focusable only until focus leaves it', () => {
  const attributes = new Map()
  const onBlur = []
  const target = {
    setAttribute: (name, value) => attributes.set(name, value),
    removeAttribute: (name) => attributes.delete(name),
    addEventListener: (type, fn, options) => type === 'blur' && onBlur.push({ fn, options }),
  }
  mods.focus.focusableUntilBlur(target)
  assert.equal(attributes.get('tabindex'), '-1')
  assert.equal(onBlur[0].options.once, true)
  onBlur[0].fn()
  assert.equal(attributes.has('tabindex'), false)
})
