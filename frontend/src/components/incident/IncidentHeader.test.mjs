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
  assert.ok(html.includes('first signal 5 Dec 2026, 19:57:40 IST'))
  assert.ok(!html.includes('opened '))
})

test('the title is not capped at 34 characters: it can use the room up to the Re-run button', () => {
  const incident = {
    id: 'INC-0007',
    title: 'HighErrorRate and HighLatency on payment, with checkout failures across order and gateway',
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
      createElement(header.IncidentHeader, { incident, investigation: null, liveStepStatus: null, connectionState: 'idle' }),
    ),
  ).replaceAll('<!-- -->', '')
  const h1 = html.match(/<h1 class="([^"]*)"/)[1]
  assert.doesNotMatch(h1, /max-w-/)
  assert.match(h1, /wrap-anywhere/, 'a long unbroken word still wraps on a small screen')
  // The title's column takes the free space and wraps the button below it only when it must.
  const column = html.match(/<div class="([^"]*)"><div class="flex flex-wrap items-center gap-2">/)[1]
  assert.match(column, /(^| )min-w-0( |$)/)
  assert.match(column, /(^| )grow( |$)|(^| )flex-1( |$)/)
})
