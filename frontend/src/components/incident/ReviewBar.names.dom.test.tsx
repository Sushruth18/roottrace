// Every rank has these three buttons, so each one says which hypothesis it is about.
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it } from 'vitest'

import { ReviewBar } from '@/components/incident/ReviewBar'
import { s7Investigation } from '@/mocks/s7'

it('Reject says its hypothesis, as Confirm and Correct do', () => {
  const hypothesis = s7Investigation.hypotheses.find((h) => h.rank === 2)!
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ReviewBar incidentId="INC-0001" hypothesis={hypothesis} />
    </QueryClientProvider>,
  )
  expect(screen.getByRole('button', { name: 'Confirm hypothesis 2' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Correct hypothesis 2' })).toBeTruthy()
  const reject = screen.getByRole('button', { name: /^Reject/ })
  const describedBy = document.getElementById(reject.getAttribute('aria-describedby') ?? '')
  expect(describedBy?.textContent).toBe('hypothesis 2')
})
