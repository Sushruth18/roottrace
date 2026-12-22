// What the review block says about approval must be what the backend enforces
// (backend/app/actions/policy.py: ALLOWED_HYPOTHESIS_STATUSES, DENIED_HYPOTHESIS_STATUSES).
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import { ReviewBar } from '@/components/incident/ReviewBar'
import { s7Investigation } from '@/mocks/s7'

const hypothesis = s7Investigation.hypotheses.find((h) => h.rank === 1)!

describe('ReviewBar', () => {
  it('does not claim that review comes before any remediation is proposed', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ReviewBar incidentId="INC-0001" hypothesis={hypothesis} />
      </QueryClientProvider>,
    )
    expect(screen.queryByText(/before any remediation is proposed/i)).toBeNull()
  })

  it('says review is optional, and what approval does need', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ReviewBar incidentId="INC-0001" hypothesis={hypothesis} />
      </QueryClientProvider>,
    )
    const text = screen.getByText(/Review is optional/).textContent ?? ''
    expect(text).toMatch(/approved while the cause is evidence-verified, confirmed or corrected/)
    expect(text).toMatch(/Rejecting it blocks approval/)
    expect(text).toMatch(/correction limits it to the corrected service/)
  })
})
