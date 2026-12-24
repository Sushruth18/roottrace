// In mock mode the store stands in for the stream. When a check ends it publishes hypothesis.updated, as
// the verify job does; the hook reads it like the stream's, so the Diagnosis tab refetches the investigation
// and shows the new trust line.
import { renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { queryKeys } from '@/lib/queries'
import { useIncidentStream } from '@/lib/useIncidentStream'

const hypothesisListeners = vi.hoisted(() => new Set<(raw: string) => void>())

vi.mock('@/lib/config', () => ({ USE_MOCKS: true, API_BASE_URL: '' }))
vi.mock('@/mocks/store', () => ({
  subscribeMockActionEvents: () => () => {},
  subscribeMockHypothesisEvents: (listener: (raw: string) => void) => {
    hypothesisListeners.add(listener)
    return () => hypothesisListeners.delete(listener)
  },
}))
vi.mock('@/mocks/runPlayer', () => ({ subscribeMockRun: () => () => {} }))

describe('a mock hypothesis.updated', () => {
  it('refreshes that investigation and the incident, and stops when the page goes', () => {
    const client = new QueryClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    )
    const { unmount } = renderHook(() => useIncidentStream('INC-0001'), { wrapper })
    expect(hypothesisListeners.size).toBe(1)

    const raw = JSON.stringify({
      id: 'mock-hyp-1',
      incident_id: 'INC-0001',
      event: 'hypothesis.updated',
      data: { investigation_id: 'INV-0001', hypothesis_id: 'HYP-0001', rank: 1, status: 'confirmed_by_remediation' },
      at: '2026-12-22T18:30:00Z',
    })
    hypothesisListeners.forEach((listener) => listener(raw))

    const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey))
    expect(keys).toContain(JSON.stringify(queryKeys.investigation('INV-0001')))
    expect(keys).toContain(JSON.stringify(queryKeys.incident('INC-0001')))

    unmount()
    expect(hypothesisListeners.size).toBe(0)
  })
})
