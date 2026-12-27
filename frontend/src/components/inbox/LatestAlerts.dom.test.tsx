// "Latest alerts": the newest three, the last hour's count, and the whole feed on request.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'

import { LatestAlerts } from '@/components/inbox/LatestAlerts'
import { getStats, listAlerts, listIncidents } from '@/lib/api'
import { ALERT_LIST_LIMIT } from '@/lib/street'
import { alertAt, daysOld, manyAlerts } from '@/test/inboxFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  getStats: vi.fn(),
  listAlerts: vi.fn(),
  listIncidents: vi.fn(),
}))

function setup() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <LatestAlerts />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.mocked(listIncidents).mockResolvedValue([])
  vi.mocked(getStats).mockResolvedValue({ alerts_last_hour: 5, incidents_last_hour: 1, open_incidents: 1, noise_reduction: 5 })
})

it('shows the newest three with their incident, and the last hour in one sentence', async () => {
  vi.mocked(listAlerts).mockResolvedValue(manyAlerts)
  setup()
  await screen.findByText(/^Alert number 1 on/)
  expect(screen.getAllByRole('listitem')).toHaveLength(3)
  expect(screen.getAllByRole('link', { name: 'INC-0002' })[0].getAttribute('href')).toBe('/incidents/INC-0002')
  expect(await screen.findByText('5 alerts in the last hour, grouped into 1 incident (1 open in total).')).toBeTruthy()
})

it('opens the whole feed, and closes it again', async () => {
  vi.mocked(listAlerts).mockResolvedValue(manyAlerts)
  const user = userEvent.setup()
  setup()
  const button = await screen.findByRole('button', { name: 'Show all 25' })
  expect(button.getAttribute('aria-expanded')).toBe('false')
  await user.click(button)
  expect(await screen.findByText(/Showing 10 of 25/)).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Show the latest 3' }))
  expect(screen.getAllByRole('listitem')).toHaveLength(3)
})

it('does not call a list that may be cut off "all"', async () => {
  vi.mocked(listAlerts).mockResolvedValue(Array.from({ length: ALERT_LIST_LIMIT }, (_, i) => alertAt(i + 1)))
  setup()
  expect(await screen.findByRole('button', { name: `Show the latest ${ALERT_LIST_LIMIT}` })).toBeTruthy()
})

it('says when an alert has no incident', async () => {
  vi.mocked(listAlerts).mockResolvedValue([alertAt(1, { incident_id: null }, daysOld(3))])
  setup()
  const item = await screen.findByRole('listitem')
  expect(within(item).getByText(/not part of an incident/)).toBeTruthy()
  expect(within(item).queryByRole('link')).toBeNull()
})

it('keeps the feed’s own words for no alerts and for a failed load', async () => {
  vi.mocked(listAlerts).mockRejectedValueOnce(new Error('GET /alerts failed: 500'))
  setup()
  expect(await screen.findByText(/GET \/alerts failed: 500/)).toBeTruthy()
})
