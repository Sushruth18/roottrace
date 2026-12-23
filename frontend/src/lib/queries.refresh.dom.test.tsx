// INC-0019: alerts joined the incident after the page had read it, and nothing read it again while the event
// stream was live (the backend sends no event when an alert joins). The Inbox had the same gap. These hooks
// now re-read on their own; the API module is mocked, so no request leaves the test.
import type { ReactNode } from 'react'
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getIncident, listIncidents } from '@/lib/api'
import { useIncident, useIncidents } from '@/lib/queries'
import { incidentOf } from '@/test/inboxFixtures'
import type { IncidentDetail } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  getIncident: vi.fn(),
  listIncidents: vi.fn(),
}))

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const detail = (status: IncidentDetail['incident']['status']): IncidentDetail => ({
  incident: incidentOf('INC-0019', status, '2026-12-23T15:30:38Z'),
  alerts: [],
  latest_investigation: null,
})

/** Lets the timers run and the fetches they start settle. */
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

beforeEach(() => {
  vi.useFakeTimers()
  vi.mocked(getIncident).mockReset()
  vi.mocked(listIncidents).mockReset()
})
afterEach(() => vi.useRealTimers())

describe('useIncident', () => {
  it('re-reads the incident every few seconds while it is not resolved, with the stream live', async () => {
    vi.mocked(getIncident).mockResolvedValue(detail('diagnosed'))
    renderHook(() => useIncident('INC-0019'), { wrapper })
    await pass(0)
    expect(getIncident).toHaveBeenCalledTimes(1)
    await pass(5000)
    expect(getIncident).toHaveBeenCalledTimes(2)
    await pass(5000)
    expect(getIncident).toHaveBeenCalledTimes(3)
  })

  it('stops once the incident is resolved', async () => {
    vi.mocked(getIncident).mockResolvedValue(detail('resolved'))
    renderHook(() => useIncident('INC-0019'), { wrapper })
    await pass(0)
    await pass(15_000)
    expect(getIncident).toHaveBeenCalledTimes(1)
  })

  it('still polls at the faster rate it is given while the stream is down', async () => {
    vi.mocked(getIncident).mockResolvedValue(detail('resolved'))
    renderHook(() => useIncident('INC-0019', 1000), { wrapper })
    await pass(0)
    await pass(3000)
    expect(getIncident).toHaveBeenCalledTimes(4)
  })
})

describe('useIncidents', () => {
  it('re-reads the list every 5 seconds', async () => {
    vi.mocked(listIncidents).mockResolvedValue([])
    renderHook(() => useIncidents(), { wrapper })
    await pass(0)
    expect(listIncidents).toHaveBeenCalledTimes(1)
    await pass(5000)
    expect(listIncidents).toHaveBeenCalledTimes(2)
  })
})
