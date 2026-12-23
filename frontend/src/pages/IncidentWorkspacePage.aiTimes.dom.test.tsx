// A clock with no zone in AI-written text is UTC, and its day is the incident's (DESIGN.md, Times). INC-0001's
// first signal is 30 Nov 2026, 10:09:20 UTC (15:39:20 IST), so "at 20:00" is 30 Nov 20:00 UTC: 1 Dec, 01:30
// IST, and the page says that date, as it is not the incident's IST day. Without the incident's day the page
// could only say "01:30 IST". The API module is mocked, so these tests send no request anywhere.
import { render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { getInvestigation, listActions } from '@/lib/api'
import { s7IncidentId, s7Investigation, s7ProposedAction } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import type { Investigation } from '@/types/api'

const SHOWN = '1 Dec 2026, 01:30 IST'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  getInvestigation: vi.fn(),
  listActions: vi.fn(),
}))

const investigation = {
  ...s7Investigation,
  summary: 'Checkout errors began at 20:00 on payment.',
  hypotheses: s7Investigation.hypotheses.map((h) =>
    h.rank === 1
      ? { ...h, supporting_evidence: h.supporting_evidence.map((c, i) => (i === 0 ? { ...c, claim: 'payment image changed at 20:00.' } : c)) }
      : h,
  ),
} as Investigation

function setup() {
  vi.mocked(getInvestigation).mockResolvedValue(investigation)
  vi.mocked(listActions).mockResolvedValue([{ ...s7ProposedAction, expected_effect: 'Errors stop by 20:00.' }])
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}`],
  })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe("clocks with no zone in AI-written text, on the incident's day", () => {
  it('reads them in IST on the day of the incident, in the summary, the claims and the proposed action', async () => {
    setup()
    const summary = await screen.findByRole('region', { name: 'Investigation summary' })
    expect(within(summary).getByText(`Checkout errors began at ${SHOWN} on payment.`)).toBeTruthy()
    expect(await screen.findByText(`payment image changed at ${SHOWN}.`)).toBeTruthy()
    const action = screen.getByRole('region', { name: 'Proposed action' })
    expect(await within(action).findByText(`Errors stop by ${SHOWN}.`, { exact: false })).toBeTruthy()
  })
})
