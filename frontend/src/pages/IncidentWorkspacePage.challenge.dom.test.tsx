// The Challenge tab: its place among the tabs, its address, and the Diagnosis button that opens it.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { expect, it } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

function open(search = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}${search}`],
  })
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return router
}

it('stands between Actions and Code Fix and opens from ?tab=challenge', async () => {
  open('?tab=challenge')
  await screen.findByRole('tab', { name: 'Challenge', selected: true })
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual([
    'Diagnosis',
    'Signals',
    'Timeline',
    'Actions',
    'Challenge',
    'Code Fix',
  ])
  expect(await screen.findByRole('combobox', { name: 'Suspected cause' }, { timeout: 8000 })).toBeTruthy()
}, 30_000)

it('is opened by the Diagnosis button, and focus goes to the tab', async () => {
  const router = open()
  await userEvent.click(await screen.findByRole('button', { name: 'Challenge this answer' }, { timeout: 8000 }))
  const tab = await screen.findByRole('tab', { name: 'Challenge', selected: true })
  expect(router.state.location.search).toBe('?tab=challenge')
  expect(document.activeElement).toBe(tab)
}, 30_000)
