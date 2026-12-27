// The live mock: alerts end one by one while their incidents stay open, then the incidents close.
import { expect, it } from 'vitest'

import { buildStreet, knownAlerts, streetHeading } from '@/lib/street'
import { inboxMockAlerts, inboxMockIncidents } from '@/mocks/inboxMock'
import { alertsStopAt } from '@/mocks/inboxScenarios'
import { s7IncidentSummary, s7PackAlerts } from '@/mocks/s7'

const start = { incidents: [...inboxMockIncidents, s7IncidentSummary], alerts: [...inboxMockAlerts, ...s7PackAlerts] }

it.each([
  [0, '5 of 7 parts are shaking.', 2, 0],
  [8, '4 of 7 parts are shaking.', 2, 0],
  [16, '3 of 7 parts are shaking.', 2, 1],
  [26, '2 of 7 parts are shaking.', 2, 1],
  [32, 'Everything is standing still.', 2, 2],
  [46, 'Everything is standing still.', 1, 1],
  [54, 'Everything is standing still.', 0, 0],
])('after %i seconds: %s', (seconds, heading, open, stopped) => {
  const now = alertsStopAt(start, seconds, Date.now())
  const street = buildStreet(now.incidents, knownAlerts(now.alerts, undefined))
  expect(streetHeading(street)).toBe(heading)
  expect(street.open).toHaveLength(open)
  expect(street.open.filter((item) => item.stopped)).toHaveLength(stopped)
})
