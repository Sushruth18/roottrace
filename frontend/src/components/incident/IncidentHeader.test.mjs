// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from './ssrTestServer.mjs'

let server
let header

before(async () => {
  server = await ssrTestServer()
  header = await server.ssrLoadModule('/src/components/incident/IncidentHeader.tsx')
})
after(() => server.close())

test('the first alert time is labelled "first signal"', () => {
  const incident = {
    id: 'INC-0006',
    title: 'HighErrorRate on order',
    status: 'diagnosed',
    severity: 'critical',
    opened_at: '2026-12-05T14:27:40Z',
    alert_count: 5,
    services: ['order'],
  }
  const html = renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(header.IncidentHeader, {
        incident,
        investigation: null,
        liveStepStatus: null,
        connectionState: 'idle',
      }),
    ),
  ).replaceAll('<!-- -->', '')
  assert.ok(html.includes('first signal 2026-12-05 14:27:40Z'))
  assert.ok(!html.includes('opened '))
})
