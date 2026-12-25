// The two lines under the incident title that hold for every tab: the verified fix, and what a replay read.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'

import { IncidentHeader } from '@/components/incident/IncidentHeader'
import { s7IncidentSummary, s7Investigation } from '@/mocks/s7'
import type { TelemetryInfo } from '@/types/api'

function renderHeader(props: Partial<Parameters<typeof IncidentHeader>[0]> = {}) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <IncidentHeader incident={s7IncidentSummary} investigation={null} liveStepStatus="done" connectionState="idle" {...props} />
    </QueryClientProvider>,
  ).container
}

describe('the verified fix', () => {
  it('is one line with the real time, and opens the Actions tab', async () => {
    const onOpenActions = vi.fn()
    renderHeader({ fixVerifiedAt: '2026-12-24T12:48:44Z', onOpenActions })
    const line = screen.getByText('Fix verified at 18:18:44 IST')
    await userEvent.setup().click(line)
    expect(onOpenActions).toHaveBeenCalledOnce()
    // Green is the border and the check, never the words.
    expect(line.closest('[data-fix-verified]')?.className).not.toMatch(/text-healthy/)
  })

  it('is not there without one', () => {
    expect(renderHeader().querySelector('[data-fix-verified]')).toBeNull()
  })
})

describe('the replay line', () => {
  const replayOf = (telemetry: Partial<TelemetryInfo> | null) =>
    renderHeader({
      investigation: { ...s7Investigation, mode: 'bundle', telemetry: telemetry as TelemetryInfo | null },
    }).querySelector('[data-replay]')?.textContent?.trim()

  it('gives the time the telemetry was captured, not when the run started', () => {
    expect(replayOf({ captured_at: '2026-12-13T12:28:58Z' })).toBe('Replay of telemetry captured at 13 Dec 2026, 17:58:58 IST.')
  })

  it('leaves the time out when the API sends none', () => {
    expect(replayOf({ captured_at: null })).toBe('Replay of captured telemetry.')
    expect(replayOf(null)).toBe('Replay of captured telemetry.')
  })
})
