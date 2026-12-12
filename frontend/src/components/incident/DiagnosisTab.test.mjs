// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from './ssrTestServer.mjs'

let server
let diagnosisMod
let mocks

before(async () => {
  server = await ssrTestServer()
  diagnosisMod = await server.ssrLoadModule('/src/components/incident/DiagnosisTab.tsx')
  mocks = await server.ssrLoadModule('/src/mocks/s7.ts')
})
after(() => server.close())

function renderDiagnosis(investigationOverrides) {
  const investigation = {
    ...mocks.s7Investigation,
    ...investigationOverrides,
  }
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(diagnosisMod.DiagnosisTab, {
        incident: mocks.s7IncidentSummary,
        investigation,
        selectedService: null,
        onClearServiceFilter: () => {},
        onSelectEvidence: () => {},
      }),
    ),
  ).replaceAll('<!-- -->', '')
}

test('degraded banner displays trimmed degraded_reason when provided', () => {
  const html = renderDiagnosis({
    status: 'degraded',
    degraded: true,
    degraded_reason: '  Gemini rate limit (429) — using scorer fallback.  ',
  })
  assert.ok(html.includes('role="alert"'))
  assert.ok(html.includes('Gemini rate limit (429) — using scorer fallback.'))
  assert.ok(!html.includes('Gemini unavailable — ranking below is rule-based only.'))
})

test('degraded banner falls back to default message when degraded_reason is null, undefined, or empty', () => {
  const fallbackText = 'Gemini unavailable — ranking below is rule-based only.'
  for (const degraded_reason of [null, undefined, '   ']) {
    const html = renderDiagnosis({
      status: 'degraded',
      degraded: true,
      degraded_reason,
    })
    assert.ok(html.includes('role="alert"'))
    assert.ok(html.includes(fallbackText))
  }

  const healthyHtml = renderDiagnosis({
    status: 'done',
    degraded: false,
    degraded_reason: null,
  })
  assert.ok(!healthyHtml.includes('role="alert"'))
})
