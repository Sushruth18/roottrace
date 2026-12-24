// The feed re-reads every 5 seconds (with the rest of the Inbox). A new alert lands on top; the rows the reader
// could see stay in the list, so focus on one of them is never dropped.
import { act, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AlertFeed } from '@/components/inbox/AlertFeed'
import { listAlerts, listIncidents } from '@/lib/api'
import { alertAt, incidentOf, manyAlerts } from '@/test/inboxFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listAlerts: vi.fn(),
  listIncidents: vi.fn(),
}))

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
  vi.mocked(listIncidents).mockResolvedValue([incidentOf('INC-0002', 'resolved', '2026-12-01T00:00:00Z')])
  vi.mocked(listAlerts).mockResolvedValue(manyAlerts)
})
afterEach(() => vi.useRealTimers())

/** The refetch's answer reaches the screen over a few timer turns. */
async function settle() {
  for (let i = 0; i < 5; i++) await act(() => vi.advanceTimersByTimeAsync(50))
}

describe('AlertFeed refresh', () => {
  it('adds a new alert on top and keeps every row that was shown, so focus stays', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <AlertFeed />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(0))
    const rows = screen.getAllByRole('listitem')
    expect(rows).toHaveLength(10)
    const last = rows[9]
    last.focus()

    vi.mocked(listAlerts).mockResolvedValue([alertAt(0, { id: 'alert-new', name: 'A new alert' }, 1000), ...manyAlerts])
    await act(() => vi.advanceTimersByTimeAsync(5000))
    await settle()

    expect(screen.getByText('A new alert')).toBeTruthy()
    expect(screen.getAllByRole('listitem')).toHaveLength(11)
    expect(last.isConnected).toBe(true)
    expect(document.activeElement).toBe(last)
  })
})
