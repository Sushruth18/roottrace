// A first load that fails says so and offers "Try again", and is never drawn as something that is not there:
// an investigation that could not be loaded is not "No investigation yet". The API module is mocked, so these
// tests send no request anywhere.
import { configure, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { ApiError, getIncident, getInvestigation, getTopology, listActions, listEvidence } from '@/lib/api'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    getIncident: vi.fn(actual.getIncident),
    getInvestigation: vi.fn(actual.getInvestigation),
    getTopology: vi.fn(actual.getTopology),
    listActions: vi.fn(actual.listActions),
    listEvidence: vi.fn(actual.listEvidence),
  }
})
configure({ asyncUtilTimeout: 8000 })

const mocked = { getIncident, getInvestigation, getTopology, listActions, listEvidence }
type Call = keyof typeof mocked
let actual: typeof import('@/lib/api')
beforeEach(async () => {
  actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api')
  for (const name of Object.keys(mocked) as Call[]) works(name)
})
const works = (name: Call) => vi.mocked(mocked[name] as () => Promise<unknown>).mockImplementation(actual[name] as never)
const fails = (name: Call, error: Error = new Error('GET failed: 500')) =>
  vi.mocked(mocked[name] as () => Promise<unknown>).mockRejectedValue(error)

function setup(tab = 'diagnosis') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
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
  return userEvent.setup()
}

describe('an investigation that could not be loaded', () => {
  it('is an error with "Try again", not "No investigation yet", and the answer after it', async () => {
    fails('getInvestigation')
    const user = setup()
    const block = await screen.findByRole('region', { name: 'Diagnosis not loaded' })
    expect(within(block).getByRole('alert').textContent).toContain('GET failed: 500')
    expect(screen.queryByText('No investigation yet')).toBeNull()
    expect(screen.queryByText(/Use Re-run investigation/)).toBeNull()

    works('getInvestigation')
    await user.click(within(block).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('article', { name: 'Hypothesis 1' })).toBeTruthy()
    expect(screen.queryByRole('region', { name: 'Diagnosis not loaded' })).toBeNull()
  }, 20_000)
})

describe('an incident that could not be loaded', () => {
  it('can be tried again', async () => {
    fails('getIncident')
    const user = setup()
    await screen.findByRole('link', { name: 'Back to inbox' })
    works('getIncident')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { level: 1, name: /Checkout 5xx/ })).toBeTruthy()
  }, 20_000)

  it('offers no retry when the backend says there is no such incident', async () => {
    fails('getIncident', new ApiError(404, 'incident not found', 'not_found'))
    setup()
    await screen.findByRole('link', { name: 'Back to inbox' })
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })
})

describe('the other parts of the page', () => {
  it.each([
    ['listEvidence', 'diagnosis', 'All the evidence'],
    ['getTopology', 'diagnosis', 'Service map'],
    ['listActions', 'diagnosis', 'Suggested fix'],
  ] as const)('%s: its block on the %s tab says so and asks again', async (call, tab, name) => {
    fails(call)
    const user = setup(tab)
    const block = await screen.findByRole('region', { name })
    expect((await within(block).findByRole('alert')).textContent).toContain('GET failed: 500')
    works(call)
    await user.click(within(block).getByRole('button', { name: 'Try again' }))
    await vi.waitFor(() => expect(within(screen.getByRole('region', { name: new RegExp(`^${name}`) })).queryByRole('alert')).toBeNull())
  }, 20_000)

  it('the Actions tab says so and asks again', async () => {
    fails('listActions')
    const user = setup('actions')
    const panel = await screen.findByRole('tabpanel', { name: 'Actions' })
    expect((await within(panel).findByRole('alert')).textContent).toContain('GET failed: 500')
    works('listActions')
    await user.click(within(panel).getByRole('button', { name: 'Try again' }))
    expect(await within(panel).findByRole('article')).toBeTruthy()
  }, 20_000)
})
