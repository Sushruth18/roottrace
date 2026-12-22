// The incident list: unresolved incidents first and plain resolved ones, one state at a time.
import { render, screen, within } from '@testing-library/react'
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

describe('IncidentList', () => {
  it('lists open incidents before resolved ones, whatever order the server sent', async () => {
    vi.mocked(listIncidents).mockResolvedValue([
      incidentOf('INC-0003', 'resolved', '2026-12-13T10:00:00Z'),
      incidentOf('INC-0002', 'resolved', '2026-12-12T10:00:00Z'),
      incidentOf('INC-0001', 'diagnosed', '2026-12-01T10:00:00Z'),
    ])
    setup()
    await screen.findByText('Title of INC-0001')
    const ids = screen.getAllByRole('link').map((l) => l.textContent?.match(/INC-\d+/)?.[0])
    expect(ids).toEqual(['INC-0001', 'INC-0003', 'INC-0002'])
  })

  it('makes an open incident stand out and a resolved one quieter', async () => {
    vi.mocked(listIncidents).mockResolvedValue([
      incidentOf('INC-0002', 'resolved', '2026-12-13T10:00:00Z'),
      incidentOf('INC-0001', 'open', '2026-12-01T10:00:00Z'),
    ])
    setup()
    const open = (await screen.findByText('Title of INC-0001')).className
    const resolved = screen.getByText('Title of INC-0002').className
    expect(open).toMatch(/font-bold/)
    expect(resolved).not.toMatch(/font-bold/)
    expect(resolved).toMatch(/text-muted-foreground/)
    const resolvedRow = screen.getByText('Title of INC-0002').closest('tr')!
    expect(within(resolvedRow).getByText('Resolved').className).not.toMatch(/bg-/)
  })

  it('counts open and resolved incidents in its description', async () => {
    vi.mocked(listIncidents).mockResolvedValue([
      incidentOf('INC-0003', 'resolved', '2026-12-13T10:00:00Z'),
      incidentOf('INC-0002', 'resolved', '2026-12-12T10:00:00Z'),
      incidentOf('INC-0001', 'open', '2026-12-01T10:00:00Z'),
    ])
    setup()
    expect(await screen.findByText('1 open, 2 resolved.')).toBeTruthy()
  })

  it('does not show a top cause the list endpoint does not return', async () => {
    vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0001', 'open', '2026-12-01T10:00:00Z')])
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
    expect(await screen.findByText('No incidents match this filter.')).toBeTruthy()
    expect(screen.queryByText('Loading incidents…')).toBeNull()
    second.unmount()

    vi.mocked(listIncidents).mockRejectedValueOnce(new Error('GET /incidents failed: 500'))
    setup()
    expect((await screen.findByRole('alert')).textContent).toContain('GET /incidents failed: 500')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  })
})
