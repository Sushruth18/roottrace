// Run from frontend/: node --test "src/**/*.test.mjs"
import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { ssrTestServer } from '../incident/ssrTestServer.mjs'

let server
let strip
let badge

before(async () => {
  server = await ssrTestServer()
  strip = await server.ssrLoadModule('/src/components/inbox/StatsStrip.tsx')
  badge = await server.ssrLoadModule('/src/components/layout/ModelBadge.tsx')
})
after(() => server.close())

function sentence(stats) {
  return renderToStaticMarkup(
    createElement(strip.StatsStrip, { stats, isLoading: false, isError: false }),
  )
    .replaceAll('<!-- -->', '')
    .replace(/<[^>]+>/g, '')
}

test('no alerts and open incidents: says how many are open', () => {
  const text = sentence({ alerts_last_hour: 0, incidents_last_hour: 0, open_incidents: 2 })
  assert.equal(text, 'No alerts in the last hour. 2 open incidents.')
  assert.equal(
    sentence({ alerts_last_hour: 0, incidents_last_hour: 0, open_incidents: 1 }),
    'No alerts in the last hour. 1 open incident.',
  )
})

test('no alerts and nothing open: all resolved', () => {
  const text = sentence({ alerts_last_hour: 0, incidents_last_hour: 0, open_incidents: 0 })
  assert.equal(text, 'No alerts in the last hour. All incidents resolved.')
})

test('alerts in the last hour keep the grouping sentence', () => {
  const text = sentence({ alerts_last_hour: 12, incidents_last_hour: 1, open_incidents: 3 })
  assert.equal(text, '12 alerts in the last hour, grouped into 1 incident (3 open in total).')
})

test('model badge is hidden when the model is unknown', () => {
  assert.equal(renderToStaticMarkup(createElement(badge.ModelBadge, {})), '')
  assert.equal(renderToStaticMarkup(createElement(badge.ModelBadge, { model: null })), '')
})
