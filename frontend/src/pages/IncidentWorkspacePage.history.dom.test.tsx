// The workspace tabs are places in the history: one click on a tab is one entry, so Back goes to the tab
// before it in one press. Radix asks for the new tab twice in one click (on mousedown and on focus),
// before the URL has changed.
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

// The whole incident page, several clicks: on a busy machine that can pass vitest's 5 seconds.
vi.setConfig({ testTimeout: 30_000 })

function setup(incidentId: string = s7IncidentId, search = "") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${incidentId}${search}`],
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

    await act(async () => { await router.navigate(-1) })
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

it('opens Code Fix once and returns focus after inspecting the isolated log', async () => {
  const { user, router, pushes } = setup('INC-9001')
  await user.click(await screen.findByRole('tab', { name: 'Code Fix' }))
  expect(pushes).toEqual(['?tab=code-fix'])
  const chip = await screen.findByRole('button', { name: /E-L-901/ })
  chip.focus()
  await user.keyboard('{Enter}')
  expect(router.state.location.search).toContain('ev=E-L-901')
  expect((await screen.findByRole('complementary', { name: 'Evidence detail' })).textContent).toContain('TypeError')
  await user.keyboard('{Escape}')
  expect(document.activeElement).toBe(chip)
  expect(router.state.location.search).toBe('?tab=code-fix')
  await router.navigate(-1)
  await screen.findByRole('tab', { name: 'Diagnosis', selected: true })
})

it('opens the dedicated demo directly and renders one complete comparison', async () => {
  const { user } = setup('INC-9001', '?tab=code-fix')
  await user.click(await screen.findByRole('button', { name: 'Draft a fix' }))
  await screen.findByText('Awaiting human approval.')
  expect(screen.getAllByRole('heading', {name: 'Proof'})).toHaveLength(1)
  expect(screen.getByText('ec05ac0')).toBeTruthy()
  expect(screen.getByText(/discount_percent or 0/).textContent).toBe('    return price_cents - price_cents * (discount_percent or 0) // 100')
})

it('does not offer the inventory workflow on an unrelated investigation', async () => {
  setup(s7IncidentId, '?tab=code-fix')
  await screen.findByText('Code unavailable')
  expect(screen.queryByLabelText('Sample state')).toBeNull()
  expect(screen.queryByText('Draft a fix')).toBeNull()
})

it('opens the current code by keyboard with one cached read, preserves search and navigates both ways', async () => {
  const api = await import('@/lib/api')
  const read = vi.spyOn(api, 'getCode')
  const write = vi.spyOn(api, 'writeCodeFix')
  try {
    const { user, router, pushes } = setup('INC-9001', '?keep=yes')
    const link = await screen.findByRole('button', { name: 'View Code Fix' })
    link.focus()
    await user.keyboard('{Enter}')
    const tab = await screen.findByRole('tab', { name: 'Code Fix', selected: true })
    expect(document.activeElement).toBe(tab)
    expect(pushes).toEqual(['?keep=yes&tab=code-fix'])
    expect(router.state.location.pathname).toBe('/incidents/INC-9001')
    await act(async () => { await router.navigate(-1) })
    expect(router.state.location.search).toBe('?keep=yes')
    await screen.findByRole('button', { name: 'View Code Fix' })
    await act(async () => { await router.navigate(1) })
    expect(router.state.location.search).toBe('?keep=yes&tab=code-fix')
    await screen.findByRole('list', { name: 'Correction progress' })
    expect(read.mock.calls).toEqual([['INV-9001']])
    expect(write).not.toHaveBeenCalled()
  } finally {
    read.mockRestore()
    write.mockRestore()
  }
})
