// The workspace tabs are places in the history: one click on a tab is one entry, so Back goes to the tab
// before it in one press. Radix asks for the new tab twice in one click (on mousedown and on focus),
// before the URL has changed.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

// The whole incident page, several clicks: on a busy machine that can pass vitest's 5 seconds.
vi.setConfig({ testTimeout: 30_000 })

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}`],
  })
  const pushes: string[] = []
  router.subscribe((state) => {
    if (state.historyAction === 'PUSH') pushes.push(state.location.search)
  })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { router, pushes, user: userEvent.setup() }
}

describe('workspace tabs in the history', () => {
  it('adds one entry per tab click, and Back returns to the previous tab in one press', async () => {
    const { router, pushes, user } = setup()
    await screen.findByRole('tab', { name: 'Actions' })

    await user.click(screen.getByRole('tab', { name: 'Actions' }))
    await screen.findByRole('tab', { name: 'Actions', selected: true })
    expect(pushes).toEqual(['?tab=actions'])

    await user.click(screen.getByRole('tab', { name: 'Timeline' }))
    await screen.findByRole('tab', { name: 'Timeline', selected: true })
    expect(pushes).toEqual(['?tab=actions', '?tab=timeline'])

    await router.navigate(-1)
    expect(router.state.location.search).toBe('?tab=actions')
    await screen.findByRole('tab', { name: 'Actions', selected: true })
  })

  it('adds no entry for a click on the tab already shown', async () => {
    const { pushes, user } = setup()
    await screen.findByRole('tab', { name: 'Diagnosis', selected: true })
    await user.click(screen.getByRole('tab', { name: 'Diagnosis' }))
    expect(pushes).toEqual([])
  })

  it('still adds an entry for a tab left and then chosen again after Back', async () => {
    const { router, pushes, user } = setup()
    await screen.findByRole('tab', { name: 'Actions' })
    await user.click(screen.getByRole('tab', { name: 'Actions' }))
    await screen.findByRole('tab', { name: 'Actions', selected: true })
    await router.navigate(-1)
    await screen.findByRole('tab', { name: 'Diagnosis', selected: true })
    await user.click(screen.getByRole('tab', { name: 'Actions' }))
    await screen.findByRole('tab', { name: 'Actions', selected: true })
    expect(pushes).toEqual(['?tab=actions', '?tab=actions'])
  })
})
