// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'

import { ssrTestServer } from '../incident/ssrTestServer.mjs'

let server
let row
let rowClick

before(async () => {
  server = await ssrTestServer()
  row = await server.ssrLoadModule('/src/components/inbox/IncidentRow.tsx')
  rowClick = await server.ssrLoadModule('/src/lib/rowClick.ts')
})
after(() => server.close())

const incident = {
  id: 'INC-0001',
  title: 'Checkout 5xx across gateway and payment',
  status: 'diagnosed',
  severity: 'critical',
  opened_at: '2026-11-30T10:09:20Z',
  alert_count: 4,
  services: ['gateway', 'payment'],
}

const render = () =>
  renderToStaticMarkup(
    createElement(
      MemoryRouter,
      null,
      createElement('table', null, createElement('tbody', null, createElement(row.IncidentRow, { incident }))),
    ),
  )

test('the incident ID is one real link, so the browser can open it in a new tab, and the title is beside it', () => {
  const links = [...render().matchAll(/<a [^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)]
  assert.equal(links.length, 1)
  assert.equal(links[0][1], '/incidents/INC-0001')
  assert.equal(links[0][2], 'INC-0001')
  assert.ok(render().includes('Checkout 5xx across gateway and payment'))
})

test('the table row stays a row: no link role and no tab stop of its own', () => {
  const tr = render().match(/<tr[^>]*>/)[0]
  // Written out, because a phone lays the row out as a block and may then drop the role.
  assert.match(tr, /role="row"/)
  assert.doesNotMatch(tr, /tabindex=/i)
})

test('the incident ID and service names are not machine-translated', () => {
  const html = render()
  assert.match(html, /<a[^>]*translate="no"[^>]*>INC-0001<\/a>/)
  assert.match(html, /<span[^>]*translate="no"[^>]*>gateway, payment<\/span>/)
})

const click = (over = {}, insideControl = false) => ({
  button: 0,
  metaKey: false,
  ctrlKey: false,
  shiftKey: false,
  altKey: false,
  defaultPrevented: false,
  target: { closest: () => (insideControl ? {} : null) },
  ...over,
})

test('a plain click on the row opens the incident', () => {
  assert.equal(rowClick.isPlainRowClick(click()), true)
})

test('the row ignores clicks the link or the browser should handle', () => {
  for (const over of [{ metaKey: true }, { ctrlKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }, { defaultPrevented: true }]) {
    assert.equal(rowClick.isPlainRowClick(click(over)), false, JSON.stringify(over))
  }
  assert.equal(rowClick.isPlainRowClick(click({}, true)), false, 'a click inside the link')
})
