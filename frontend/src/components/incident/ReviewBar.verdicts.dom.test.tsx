// An answer the evidence does not support, and an "unknown" one, name nothing a person could confirm: they can be
// corrected (or rejected), and Confirm is not there, not even greyed out (backend/app/reviews/service.py).
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it } from 'vitest'

import { ReviewBar } from '@/components/incident/ReviewBar'
import { s7Investigation } from '@/mocks/s7'
import type { HypothesisView } from '@/types/api'

const lead = s7Investigation.hypotheses.find((h) => h.rank === 1)!

function mount(over: Partial<HypothesisView>) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ReviewBar incidentId="INC-0001" hypothesis={{ ...lead, ...over }} last />
    </QueryClientProvider>,
  )
}

it.each<[string, Partial<HypothesisView>]>([
  ['unsupported', { status: 'unsupported', allowed_verdicts: ['correct', 'reject'] }],
  ['unknown', { status: 'unsupported', fault_category: 'unknown', allowed_verdicts: ['correct', 'reject'] }],
  ['unsupported, from an API that lists no verdicts', { status: 'unsupported', allowed_verdicts: undefined }],
  ['unknown, whatever its status says', { fault_category: 'unknown', allowed_verdicts: ['confirm', 'correct', 'reject'] }],
])('%s: Correct and Reject, never Confirm', (_name, over) => {
  mount(over)
  expect((screen.getByRole('button', { name: 'Correct hypothesis 1' }) as HTMLButtonElement).disabled).toBe(false)
  expect((screen.getByRole('button', { name: 'Reject' }) as HTMLButtonElement).disabled).toBe(false)
  expect(screen.queryByRole('button', { name: /Confirm/ })).toBeNull()
  expect(screen.queryByLabelText('Note (optional)')).toBeNull()
})

it('an answer the evidence supports can still be confirmed', () => {
  mount({})
  expect((screen.getByRole('button', { name: 'Confirm hypothesis 1' }) as HTMLButtonElement).disabled).toBe(false)
})
