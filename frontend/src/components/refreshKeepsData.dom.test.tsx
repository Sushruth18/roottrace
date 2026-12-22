// A refresh that fails after a list has loaded (a refetch on focus, after an event, after a write) keeps
// what is on screen and says it could not refresh, instead of replacing the list with the error.
// The API module is mocked: these tests send no request anywhere.
import { act, configure, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AlertFeed } from '@/components/inbox/AlertFeed'
import { IncidentList } from '@/components/inbox/IncidentList'
import { TooltipProvider } from '@/components/ui/tooltip'
import { listAlerts, listEvidence, listIncidents } from '@/lib/api'
import { s7EvidenceItems, s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import { alertAt, incidentOf } from '@/test/inboxFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listAlerts: vi.fn(),
  listIncidents: vi.fn(),
  listEvidence: vi.fn(),
}))

configure({ asyncUtilTimeout: 8000 })

const LOST = () => new TypeError('Failed to fetch')

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
}

beforeEach(() => {
  vi.mocked(listIncidents).mockReset()
  vi.mocked(listAlerts).mockReset()
  vi.mocked(listEvidence).mockReset()
  vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0001', 'diagnosed', '2026-12-01T10:00:00Z')])
  vi.mocked(listAlerts).mockResolvedValue([alertAt(1, { incident_id: 'INC-0001' })])
  vi.mocked(listEvidence).mockResolvedValue(s7EvidenceItems)
})

async function failNextRefresh(qc: QueryClient, key: readonly unknown[]) {
  await act(async () => {
    await qc.refetchQueries({ queryKey: key })
  })
}

describe('a refresh that fails keeps the loaded list', () => {
  it('incident list', async () => {
    const qc = client()
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <IncidentList />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await screen.findByText('Title of INC-0001')
    vi.mocked(listIncidents).mockRejectedValue(LOST())
    await failNextRefresh(qc, ['incidents'])
    expect(await screen.findByText(/couldn't refresh the incidents/i)).toBeTruthy()
    expect(screen.getByText('Title of INC-0001')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('alert feed', async () => {
    const qc = client()
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AlertFeed />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await screen.findByText('Alert number 1')
    vi.mocked(listAlerts).mockRejectedValue(LOST())
    await failNextRefresh(qc, ['alerts'])
    expect(await screen.findByText(/couldn't refresh the alerts/i)).toBeTruthy()
    expect(screen.getByText('Alert number 1')).toBeTruthy()
  })

  it('signals', async () => {
    const qc = client()
    const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
      initialEntries: [`/incidents/${s7IncidentId}?tab=signals`],
    })
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <RouterProvider router={router} />
        </TooltipProvider>
      </QueryClientProvider>,
    )
    await screen.findByRole('button', { name: /^Changes\b/ })
    vi.mocked(listEvidence).mockRejectedValue(LOST())
    await failNextRefresh(qc, ['evidence'])
    expect(await screen.findByText(/couldn't refresh the signals/i)).toBeTruthy()
    expect(screen.getByRole('button', { name: /^Changes\b/ })).toBeTruthy()
  })
})
