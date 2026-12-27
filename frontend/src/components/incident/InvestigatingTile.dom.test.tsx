// A slow step: screen readers hear once that the page is still waiting, never the seconds as they count up.
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { InvestigatingTile } from '@/components/incident/InvestigatingTile'
import { EMPTY_RUN, STALL_AFTER_MS } from '@/lib/investigationRun'

const NOW = Date.parse('2026-12-13T13:40:00Z')
beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(NOW)
})
afterEach(() => vi.useRealTimers())

it('announces the wait and keeps the ticking seconds out of the announced region', () => {
  render(
    <InvestigatingTile
      run={{ ...EMPTY_RUN, investigationId: 'inv-1', current: 'gemini', startedAt: NOW, lastChangeAt: NOW }}
    />,
  )
  const status = screen.getByRole('status')
  expect(status.textContent).toBe('')

  act(() => void vi.advanceTimersByTime(STALL_AFTER_MS + 1000))
  const said = status.textContent
  const seconds = screen.getByText(/The last one changed \d+ s ago/)
  expect(said).toContain('Still waiting for the next step.')
  expect(status.contains(seconds)).toBe(false)
  const before = seconds.textContent

  act(() => void vi.advanceTimersByTime(3000))
  expect(seconds.textContent).not.toBe(before)
  expect(status.textContent).toBe(said)
})
