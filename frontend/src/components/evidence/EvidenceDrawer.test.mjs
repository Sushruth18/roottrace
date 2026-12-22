// Run from frontend/: node --test "src/**/*.test.mjs"
// The evidence drawer's markup and stepping (DESIGN.md, Evidence drawer). Focus and keys need a browser.
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from '../incident/ssrTestServer.mjs'

let server
let drawer
let lib
let open
let chips
let tile

before(async () => {
  server = await ssrTestServer()
  drawer = await server.ssrLoadModule('/src/components/evidence/EvidenceDrawer.tsx')
  lib = await server.ssrLoadModule('/src/lib/evidenceList.ts')
  open = await server.ssrLoadModule('/src/lib/openEvidence.ts')
  chips = await server.ssrLoadModule('/src/components/incident/CitationChip.tsx')
  tile = await server.ssrLoadModule('/src/components/incident/EvidenceTile.tsx')
})
after(() => server.close())

const INV = 'inv-1'
const id = (n) => `E-L-${String(n).padStart(3, '0')}`
const items = Array.from({ length: 48 }, (_, i) => ({
  id: id(i + 1),
  investigation_id: INV,
  type: 'log_cluster',
  service: 'payment',
  ts_start: '2026-12-13T12:22:23Z',
  ts_end: '2026-12-13T12:25:33Z',
  summary: { text: `log cluster ${i + 1}`, data: { level: 'ERROR', examples: [{ line: `line ${i + 1}` }] } },
  query: '{service_name="payment"}',
  source_url: 'http://localhost:3100/explore',
}))

const cite = (evidence_id, verification) => ({ evidence_id, verification, claim: `claim on ${evidence_id}` })
const hypotheses = [
  {
    id: 'h1',
    rank: 1,
    suspected_service: 'payment',
    supporting_evidence: [cite(id(1), 'verified'), cite(id(2), 'unverified')],
    contradicting_evidence: [cite(id(3), 'contradicted')],
  },
]

function inClient(element, data = items, { refetching = false } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
  const key = ['evidence', INV, 'list', 'all', 'all']
  if (data) client.setQueryData(key, data)
  if (refetching) void client.invalidateQueries({ queryKey: key })
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, element))
    .replaceAll('<!-- -->', '')
}

const render = (evidenceId, { data, refetching, ...props } = {}) =>
  inClient(
    createElement(drawer.EvidenceDrawer, {
      evidenceId,
      investigationId: INV,
      hypotheses,
      focusRequest: 0,
      onStep: () => {},
      onClose: () => {},
      ...props,
    }),
    data,
    { refetching },
  )

const text = (html) => html.replace(/<[^>]+>/g, '').replaceAll('&#x27;', "'").replaceAll('&quot;', '"')
const navButton = (html, label) => html.match(new RegExp(`<button[^>]*aria-label="${label}"[^>]*>`))?.[0]
const disabled = (html, label) => / disabled=""/.test(navButton(html, label))

test('closed and never opened renders nothing', () => {
  assert.equal(render(null), '')
})

test('a plain aside labelled "Evidence detail", whose visible heading is the ID, with no dialog or backdrop', () => {
  const html = render(id(12))
  assert.match(html.match(/^<aside[^>]*>/)[0], /aria-label="Evidence detail"/)
  assert.match(html, new RegExp(`<h2[^>]*tabindex="-1"[^>]*>${id(12)}</h2>`))
  assert.doesNotMatch(html, /role="dialog"|aria-modal|data-slot="sheet/)
})

test('next from item 12 goes to item 13 of 48', () => {
  assert.ok(text(render(id(12))).includes('12 of 48'))
  assert.equal(lib.stepEvidence(items, id(12), 1), id(13))
  assert.equal(lib.stepEvidence(items, id(12), -1), id(11))
  assert.ok(text(render(id(13))).includes('13 of 48'))
})

test('the buttons are disabled at both ends, with no wrapping', () => {
  const first = render(id(1))
  assert.equal(disabled(first, 'Previous evidence'), true)
  assert.equal(disabled(first, 'Next evidence'), false)
  const last = render(id(48))
  assert.equal(disabled(last, 'Previous evidence'), false)
  assert.equal(disabled(last, 'Next evidence'), true)
  assert.equal(lib.stepEvidence(items, id(1), -1), null)
  assert.equal(lib.stepEvidence(items, id(48), 1), null)
})

test('an unknown ID says so, with a close button and nothing made up', () => {
  const html = render('E-X-999')
  assert.ok(text(html).includes("E-X-999 isn't in this investigation"))
  assert.ok(navButton(html, 'Close evidence'))
  assert.ok(!navButton(html, 'Next evidence'))
  assert.doesNotMatch(text(html), / of 48|Summary|Query/)
})

test('loading is plain text', () => {
  const html = render(id(1), { data: null })
  assert.ok(text(html).includes('Loading evidence…'))
  assert.doesNotMatch(html, /data-slot="skeleton"/)
})

test('it shows everything the item has', () => {
  const html = render(id(2))
  const shown = text(html)
  for (const part of [
    id(2),
    'Log cluster',
    'payment',
    '2026-12-13 12:22:23Z to 2026-12-13 12:25:33Z',
    'log cluster 2',
    '{service_name="payment"}',
    'ERROR',
    'line 2',
    'http://localhost:3100/explore',
  ]) {
    assert.ok(shown.includes(part), part)
  }
  assert.match(html, /<pre class="[^"]*font-mono[^"]*wrap-anywhere/)
  assert.match(html, /<a href="http:\/\/localhost:3100\/explore"[^>]*rel="noopener noreferrer"/)
})

test('a change shows a diff, a version split a table, and spans mark the error', () => {
  const withSummary = (summary) =>
    render(id(1), { data: [{ ...items[0], summary: { text: 'x', ...summary } }] })

  const change = withSummary({ data: { from: 'payment:1.4.0', to: 'payment:1.5.0', revision: 7 } })
  assert.match(change, /<del[^>]*>- payment:1\.4\.0<\/del>/)
  assert.match(change, /<ins[^>]*>\+ payment:1\.5\.0<\/ins>/)

  const asSplit = (summary) =>
    render(id(1), { data: [{ ...items[0], type: 'version_split', summary: { text: 'x', ...summary } }] })
  const split = asSplit({ '1.4.0': { requests: 12 }, '1.5.0': { requests: 34 } })
  assert.match(split, /<th[^>]*>Version<\/th><th[^>]*>Requests<\/th>/)

  const spans = withSummary({ data: { spans: [['gateway', 'GET /', 200, {}], ['payment', 'charge', 500, {}]] } })
  const rows = spans.match(/<tbody>[\s\S]*<\/tbody>/)[0].split('</tr>')
  assert.doesNotMatch(rows[0], /text-critical-text/)
  assert.match(rows[1], /<tr class="[^"]*text-critical-text/)
})

const rawOf = (type, summary) =>
  render(id(1), { data: [{ ...items[0], type, summary: { text: 'x', ...summary } }] })
const headers = (html) => [...html.matchAll(/<th [^>]*>([^<]*)<\/th>/g)].map((m) => m[1])

test('a metric with two values per point has a header for each, named by its units', () => {
  const html = rawOf('metric', { unit: 'ratio | ms', points: [['10:00', 0.001, 41]] })
  assert.deepEqual(headers(html), ['Time', 'ratio', 'ms'])
  assert.deepEqual(headers(rawOf('metric', { unit: 'ratio', points: [['10:00', 0.1]] })), ['Time', 'Value'])
})

test('a figure that only one version has still gets its column', () => {
  const html = rawOf('version_split', { data: { '1.4.0': { requests: 1 }, '1.5.0': { requests: 2, p95_ms: 900 } } })
  assert.deepEqual(headers(html), ['Version', 'Requests', 'P95 ms'])
  assert.ok(text(html).includes('900'))
})

test('nested values that are not a version split are not labelled as versions', () => {
  const html = rawOf('metric', { data: { baseline: { max: 0 }, window: { max: 1 } } })
  assert.ok(!headers(html).includes('Version'))
  assert.ok(text(html).includes('Baseline'))
})

test('a span the backend marks with error: true is highlighted like a failed status', () => {
  const html = rawOf('trace', {
    data: { spans: [['order', 'POST /orders', 200, {}], ['order', 'payment.charge', 'unset', { error: true }]] },
  })
  const rows = html.match(/<tbody>[\s\S]*<\/tbody>/)[0].split('</tr>')
  assert.doesNotMatch(rows[0], /text-critical-text/)
  assert.match(rows[1], /<tr class="[^"]*text-critical-text/)
})

test('an ID missing from a list that is being refetched is loading, not absent', () => {
  const html = text(render('E-X-999', { refetching: true }))
  assert.ok(html.includes('Loading evidence…'))
  assert.ok(!html.includes("isn't in this investigation"))
})

test('the badge is Verified only when every citation passed, and green is border and icon', () => {
  const verified = render(id(1))
  const badge = verified.match(/<span[^>]*data-badge[^>]*>[\s\S]*?<\/span>/)[0]
  assert.equal(text(badge), 'Verified')
  assert.match(badge, /border-healthy/)
  assert.match(badge, /<svg[^>]*text-healthy/)
  assert.doesNotMatch(verified, /(^|[" ])(text-healthy)[^>]*>Verified/)

  const badgeText = (html) => text(html.match(/<span[^>]*data-badge[^>]*>[\s\S]*?<\/span>/)[0])
  assert.equal(badgeText(render(id(2))), 'Not verified')
  assert.equal(badgeText(render(id(3))), 'Verified')
  assert.equal(badgeText(render(id(4))), 'Not cited')
  assert.ok(text(render(id(3))).includes('claim on E-L-003'))
  assert.ok(text(render(id(3))).includes('Contradicts'))
})

const underOpen = (openId, element) =>
  createElement(open.OpenEvidenceContext, { value: openId }, element)

test('the chip whose evidence is open is expanded and controls the drawer', () => {
  const chip = createElement(chips.CitationChip, {
    evidenceId: id(1),
    validEvidenceIds: new Set([id(1)]),
    verification: 'verified',
    onSelect: () => {},
  })
  const on = renderToStaticMarkup(underOpen(id(1), chip))
  assert.match(on, /aria-expanded="true"/)
  assert.match(on, /aria-controls="evidence-drawer"/)
  const off = renderToStaticMarkup(underOpen(id(2), chip))
  assert.match(off, /aria-expanded="false"/)
  assert.doesNotMatch(off, /aria-controls/)
})

test('the table row whose evidence is open is marked', () => {
  const html = inClient(
    underOpen(
      id(2),
      createElement(tile.EvidenceTile, {
        investigationId: INV,
        answer: undefined,
        selectedService: null,
        selectedEvidenceId: id(2),
        onSelectEvidence: () => {},
      }),
    ),
  )
  const rows = html.match(/<tbody[\s\S]*<\/tbody>/)[0].split('</tr>')
  assert.match(rows[1], /<tr[^>]*class="[^"]*bg-link-tint/)
  assert.match(rows[1], /<button[^>]*aria-expanded="true"/)
  assert.doesNotMatch(rows[0], /bg-link-tint|aria-expanded="true"/)
  assert.match(html, /<h2[^>]*data-evidence-heading[^>]*>Evidence<\/h2>/)
})
