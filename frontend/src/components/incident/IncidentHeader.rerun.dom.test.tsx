// The backend runs one investigation at a time and refuses a re-run while one is in progress (409
// investigation_running). So the button is off while a run is in progress, and says why where it is seen.
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import { IncidentHeader } from '@/components/incident/IncidentHeader'
import { s7IncidentSummary } from '@/mocks/s7'

function renderHeader(runInProgress: boolean) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <IncidentHeader
        incident={s7IncidentSummary}
        investigation={null}
        liveStepStatus={runInProgress ? 'gemini' : 'done'}
        connectionState="live"
        runInProgress={runInProgress}
      />
    </QueryClientProvider>,
  )
  return screen.getByRole('button', { name: /Re-run investigation/ })
}

describe('Re-run investigation', () => {
  it('is disabled while a run is in progress, with the reason shown and tied to the button', () => {
    const button = renderHeader(true)
    expect(button).toHaveProperty('disabled', true)
    const reason = screen.getByText('A run is in progress. Re-run is available when it ends.')
    expect(button.getAttribute('aria-describedby')).toBe(reason.id)
  })

  it('is enabled with no reason once the run has ended', () => {
    const button = renderHeader(false)
    expect(button).toHaveProperty('disabled', false)
    expect(button.getAttribute('aria-describedby')).toBeNull()
    expect(screen.queryByText(/A run is in progress/)).toBeNull()
  })
})
