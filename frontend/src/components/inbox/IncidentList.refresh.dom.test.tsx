// A new incident shows in the Inbox without a reload, and the refresh leaves the reader where they were.
import { act, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { IncidentList } from '@/components/inbox/IncidentList'
import { listIncidents } from '@/lib/api'
import { incidentOf } from '@/test/inboxFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listIncidents: vi.fn(),
}))

beforeEach(() => {
  vi.useFakeTimers()
  vi.mocked(listIncidents).mockReset()
})
afterEach(() => vi.useRealTimers())

/** The refetch's answer reaches the screen over a few timer turns. */
async function settle() {
  for (let i = 0; i < 5; i++) await act(() => vi.advanceTimersByTimeAsync(50))
}

describe('IncidentList refresh', () => {
  it('shows a newly resolved incident within 5 seconds, keeps focus where it was and never blanks the table', async () => {
    const first = [incidentOf('INC-0018', 'resolved', '2026-12-23T14:00:00Z')]
    vi.mocked(listIncidents).mockResolvedValue(first)
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <IncidentList />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(0))
    const link = screen.getByRole('link', { name: /INC-0018/ })
    link.focus()

    vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0019', 'resolved', '2026-12-23T15:30:38Z'), ...first])
    await act(() => vi.advanceTimersByTimeAsync(5000))
    await settle()

    expect(listIncidents).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('link', { name: /INC-0019/ })).toBeTruthy()
    expect(document.activeElement).toBe(link)
    expect(screen.getByRole('link', { name: /INC-0018/ })).toBe(link)
    expect(screen.queryByText(/loading incidents/i)).toBeNull()
  })
})
