// The alert feed: the newest ten with a Show more button, honest words for an alert without an incident, and
// critical never weaker than warning. The API module is mocked: these tests send no request anywhere.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AlertFeed } from '@/components/inbox/AlertFeed'
import { listAlerts, listIncidents } from '@/lib/api'
import { alertAt, daysOld, incidentOf, manyAlerts } from '@/test/inboxFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listAlerts: vi.fn(),
  listIncidents: vi.fn(),
}))

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AlertFeed />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const rows = () => screen.getAllByRole('listitem')

beforeEach(() => {
  vi.mocked(listAlerts).mockReset()
  vi.mocked(listIncidents).mockReset()
  vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0002', 'resolved', '2026-12-01T00:00:00Z')])
})

describe('the feed stops at ten', () => {
  beforeEach(() => vi.mocked(listAlerts).mockResolvedValue(manyAlerts))

  it('shows the newest ten and says how many there are', async () => {
    setup()
    await screen.findByText('Alert number 1')
    expect(rows()).toHaveLength(10)
    expect(screen.getByText('Alert number 10')).toBeTruthy()
    expect(screen.queryByText('Alert number 11')).toBeNull()
    expect(screen.getByText(/Showing 10 of 25/)).toBeTruthy()
  })

  it('shows ten more with Show more, and the button goes when nothing is left', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByText('Alert number 1')
    await user.click(screen.getByRole('button', { name: 'Show more' }))
    expect(rows()).toHaveLength(20)
    await user.click(screen.getByRole('button', { name: 'Show more' }))
    expect(rows()).toHaveLength(25)
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull()
    expect(screen.getByText(/Showing all 25/)).toBeTruthy()
  })

  it('works from the keyboard and leaves focus in the list when the button goes', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByText('Alert number 1')
    const button = screen.getByRole('button', { name: 'Show more' })
    button.focus()
    await user.keyboard('{Enter}')
    await user.keyboard('{Enter}')
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull()
    expect(document.activeElement).not.toBe(document.body)
  })

  it('has no button for ten alerts or fewer', async () => {
    vi.mocked(listAlerts).mockResolvedValue(manyAlerts.slice(0, 10))
    setup()
    await screen.findByText('Alert number 1')
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull()
  })
})

describe('an alert without an incident', () => {
  it('never says "yet" for one that is days old', async () => {
    vi.mocked(listAlerts).mockResolvedValue([
      alertAt(1, { incident_id: null, status: 'firing', ends_at: null }, daysOld(3)),
      alertAt(2, { incident_id: null, status: 'resolved' }, daysOld(9)),
    ])
    setup()
    await screen.findByText('Alert number 1')
    expect(screen.queryByText(/yet/i)).toBeNull()
    expect(screen.getAllByText('Not part of an incident')).toHaveLength(2)
  })

  it('says "Not grouped yet" only for a fresh firing alert', async () => {
    vi.mocked(listAlerts).mockResolvedValue([alertAt(1, { incident_id: null, status: 'firing', ends_at: null }, 30_000)])
    setup()
    expect(await screen.findByText('Not grouped yet')).toBeTruthy()
  })

  it('links an alert that joined an incident to it', async () => {
    vi.mocked(listAlerts).mockResolvedValue([alertAt(1)])
    setup()
    const link = await screen.findByRole('link', { name: 'INC-0002' })
    expect(link.getAttribute('href')).toBe('/incidents/INC-0002')
  })
})

describe('severity', () => {
  it('shows critical as a badge, also on an alert of a resolved incident, and warning no stronger', async () => {
    vi.mocked(listAlerts).mockResolvedValue([
      alertAt(1, { severity: 'critical' }),
      alertAt(2, { severity: 'warning' }),
    ])
    setup()
    await screen.findByText('Alert number 1')
    const [critical, warning] = rows()
    expect(within(critical).getByText('Critical').className).toMatch(/bg-critical-tint/)
    expect(within(warning).getByText('Warning').className).not.toMatch(/bg-warning-tint/)
  })

  it('shows critical and warning as badges while their incident is open', async () => {
    vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0002', 'open', '2026-12-01T00:00:00Z')])
    vi.mocked(listAlerts).mockResolvedValue([
      alertAt(1, { severity: 'critical', status: 'firing', ends_at: null }),
      alertAt(2, { severity: 'warning', status: 'firing', ends_at: null }),
    ])
    setup()
    await screen.findByText('Alert number 1')
    const [critical, warning] = rows()
    expect(within(critical).getByText('Critical').className).toMatch(/bg-critical-tint/)
    expect(within(warning).getByText('Warning').className).toMatch(/bg-warning-tint/)
  })
})

describe('loading, empty and error are different', () => {
  it('says it is loading while the request is out', () => {
    vi.mocked(listAlerts).mockReturnValue(new Promise(() => {}))
    setup()
    expect(screen.getByText('Loading alerts…')).toBeTruthy()
    expect(screen.queryByText(/No alerts/)).toBeNull()
  })

  it('says there are none, not that it is loading', async () => {
    vi.mocked(listAlerts).mockResolvedValue([])
    setup()
    expect(await screen.findByText('No alerts received yet.')).toBeTruthy()
    expect(screen.queryByText('Loading alerts…')).toBeNull()
  })

  it('shows the error as an alert, with a way to try again', async () => {
    vi.mocked(listAlerts).mockRejectedValueOnce(new Error('GET /alerts failed: 500'))
    setup()
    expect((await screen.findByRole('alert')).textContent).toContain('GET /alerts failed: 500')
    vi.mocked(listAlerts).mockResolvedValue([alertAt(1)])
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Alert number 1')).toBeTruthy()
  })
})

describe('an old ungrouped warning', () => {
  it('is as quiet as a warning of a resolved incident', async () => {
    vi.mocked(listAlerts).mockResolvedValue([alertAt(1, { incident_id: null, severity: 'warning', status: 'resolved' }, daysOld(4))])
    setup()
    await screen.findByText('Alert number 1')
    expect(within(rows()[0]).getByText('Warning').className).not.toMatch(/bg-warning-tint/)
  })
})
