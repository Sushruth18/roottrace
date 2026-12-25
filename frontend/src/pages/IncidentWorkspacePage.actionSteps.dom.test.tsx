// Fix 6: once the investigation is finished, the Actions tab has one row of steps, the action's own.
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { expect, it } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId, s7IncidentSummary, s7Investigation, s7InvestigationSummary, s7PackAlerts } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import { makeAction } from '@/test/actionFixtures'
import type { InvestigationStatus } from '@/types/api'

function open(tab: string, status: InvestigationStatus) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(queryKeys.incident(s7IncidentId), {
    incident: s7IncidentSummary,
    alerts: s7PackAlerts,
    latest_investigation: { ...s7InvestigationSummary, status },
  })
  client.setQueryData(queryKeys.investigation(s7InvestigationSummary.id), { ...s7Investigation, status })
  client.setQueryData(queryKeys.actions(s7IncidentId), [makeAction()])
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}?tab=${tab}`],
  })
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
}
const run = () => screen.queryByRole('list', { name: 'Investigation progress' })
const action = () => screen.queryByRole('list', { name: 'Steps' })

it('shows only the action’s steps on the Actions tab of a finished run', () => {
  open('actions', 'done')
  expect(action()).toBeTruthy()
  expect(run()).toBeNull()
})

it('keeps the run’s steps on the other tabs, and on Actions while a run is in progress', () => {
  open('timeline', 'done')
  expect(run()).toBeTruthy()
  document.body.innerHTML = ''
  open('actions', 'gemini')
  expect(run()).toBeTruthy()
})
