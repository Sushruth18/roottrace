// "Closed earlier": the resolved incidents, newest ten first, and the status filter that still reaches every other one.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { IncidentList } from '@/components/inbox/IncidentList'
import { listIncidents } from '@/lib/api'
import { incidentOf } from '@/test/inboxFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listIncidents: vi.fn(),
}))

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <IncidentList />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => vi.mocked(listIncidents).mockReset())

const ids = () => screen.getAllByRole('link').map((link) => link.textContent)
const day = (n: number) => `2026-12-${String(n).padStart(2, '0')}T10:00:00Z`

/** Radix Select opens on keys in jsdom, which has no pointer capture. */
async function pick(user: ReturnType<typeof userEvent.setup>, option: string) {
  screen.getByRole('combobox', { name: 'Filter incidents by status' }).focus()
  await user.keyboard('{Enter}')
  await user.click(await screen.findByRole('option', { name: option }))
}

describe('Closed earlier', () => {
  it('lists the resolved incidents, newest first, and leaves the open ones to the street', async () => {
    vi.mocked(listIncidents).mockResolvedValue([
      incidentOf('INC-0003', 'resolved', day(13)),
      incidentOf('INC-0002', 'resolved', day(12)),
      incidentOf('INC-0001', 'diagnosed', day(1)),
    ])
    setup()
    expect(await screen.findByRole('heading', { level: 2, name: 'Closed earlier' })).toBeTruthy()
    await screen.findByText('Title of INC-0003')
    expect(ids()).toEqual(['INC-0003', 'INC-0002'])
    expect(screen.getByText(/^2 resolved\./)).toBeTruthy()
  })

  it('names the services in words beside the small blocks', async () => {
    vi.mocked(listIncidents).mockResolvedValue([
      incidentOf('INC-0001', 'resolved', day(1), { services: ['payment', 'gateway'] }),
    ])
    const { container } = setup()
    expect(await screen.findByText('gateway, payment')).toBeTruthy()
    expect(container.querySelectorAll('.street-blocks > i')).toHaveLength(7)
    expect(container.querySelectorAll('.street-blocks > i[data-on]')).toHaveLength(2)
    expect(container.querySelector('.street-blocks')?.getAttribute('aria-hidden')).toBe('true')
  })

  it('shows ten, and all of them on request', async () => {
    vi.mocked(listIncidents).mockResolvedValue(
      // Newest first, as the server sends them.
      Array.from({ length: 13 }, (_, i) => incidentOf(`INC-00${22 - i}`, 'resolved', day(22 - i))),
    )
    const user = userEvent.setup()
    setup()
    await screen.findByText('Title of INC-0022')
    expect(ids()).toHaveLength(10)
    expect(ids()[0]).toBe('INC-0022')
    await user.click(screen.getByRole('button', { name: 'Show all 13' }))
    expect(ids()).toHaveLength(13)
    await user.click(screen.getByRole('button', { name: 'Show the newest 10' }))
    expect(ids()).toHaveLength(10)
  })

  it('has no Show all for ten or fewer', async () => {
    vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0001', 'resolved', day(1))])
    setup()
    await screen.findByText('Title of INC-0001')
    expect(screen.queryByRole('button', { name: /show all/i })).toBeNull()
  })
})

describe('the status filter', () => {
  it('shows every status, open ones first, and then says the status of each in words', async () => {
    vi.mocked(listIncidents).mockResolvedValue([
      incidentOf('INC-0003', 'resolved', day(13)),
      incidentOf('INC-0001', 'diagnosed', day(1)),
    ])
    const user = userEvent.setup()
    setup()
    await screen.findByText('Title of INC-0003')
    await pick(user, 'All statuses')
    expect(screen.getByRole('heading', { level: 2, name: 'All incidents' })).toBeTruthy()
    expect(ids()).toEqual(['INC-0001', 'INC-0003'])
    expect(screen.getByText(/^1 open, 1 resolved\./)).toBeTruthy()
    expect(screen.getByText('Critical, diagnosed')).toBeTruthy()
    expect(screen.getByText('Critical, resolved')).toBeTruthy()
  })

  it('asks the server for one other status, and the heading never calls those fixed', async () => {
    vi.mocked(listIncidents).mockImplementation(async (status) =>
      status === 'investigating' ? [incidentOf('INC-0005', 'investigating', day(5))] : [],
    )
    const user = userEvent.setup()
    setup()
    expect(await screen.findByText('No resolved incidents yet.')).toBeTruthy()
    await pick(user, 'Investigating')
    expect(await screen.findByText('Title of INC-0005')).toBeTruthy()
    expect(screen.queryByText(/fixed/i)).toBeNull()
  })
})

describe('IncidentList', () => {
  it('does not show a top cause the list endpoint does not return', async () => {
    vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0001', 'resolved', day(1))])
    setup()
    await screen.findByText('Title of INC-0001')
    expect(screen.queryByText(/top cause|confirmed by remediation|deployment regression/i)).toBeNull()
  })

  it('keeps loading, empty and error apart', async () => {
    vi.mocked(listIncidents).mockReturnValueOnce(new Promise(() => {}))
    const first = setup()
    expect(screen.getByText('Loading incidents…')).toBeTruthy()
    first.unmount()

    vi.mocked(listIncidents).mockResolvedValueOnce([])
    const second = setup()
    expect(await screen.findByText('No resolved incidents yet.')).toBeTruthy()
    expect(screen.queryByText('Loading incidents…')).toBeNull()
    second.unmount()

    vi.mocked(listIncidents).mockRejectedValueOnce(new Error('GET /incidents failed: 500'))
    vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0001', 'resolved', day(1))])
    setup()
    expect((await screen.findByRole('alert')).textContent).toContain('GET /incidents failed: 500')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Title of INC-0001')).toBeTruthy()
  })
})
