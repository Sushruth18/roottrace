// A refresh of the incident that fails after it loaded (the API went away while the page polls or after
// an event) keeps the incident on screen and says it could not refresh, instead of replacing the whole
// page with the error. The API module is mocked: these tests send no request anywhere.
import { act, configure, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { getIncident } from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return { ...actual, getIncident: vi.fn(actual.getIncident) }
})

configure({ asyncUtilTimeout: 8000 })

let real: typeof getIncident
beforeEach(async () => {
  real = (await vi.importActual<typeof import('@/lib/api')>('@/lib/api')).getIncident
  vi.mocked(getIncident).mockReset()
  vi.mocked(getIncident).mockImplementation(real)
})

function setup() {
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
  return qc
}

describe('a failed refresh of the incident', () => {
  it('keeps the loaded incident on screen and says it could not refresh', async () => {
    const qc = setup()
    await screen.findByRole('heading', { level: 1, name: /Checkout 5xx/ })

    vi.mocked(getIncident).mockRejectedValue(new TypeError('Failed to fetch'))
    await act(async () => {
      await qc.refetchQueries({ queryKey: queryKeys.incident(s7IncidentId) })
    })

    expect(await screen.findByText(/couldn't refresh the incident/i)).toBeTruthy()
    expect(screen.getByRole('heading', { level: 1, name: /Checkout 5xx/ })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Diagnosis' })).toBeTruthy()
    expect(screen.queryByRole('link', { name: 'Back to inbox' })).toBeNull()
  }, 20_000)

  it('still shows the error page when the incident never loaded', async () => {
    vi.mocked(getIncident).mockRejectedValue(new TypeError('Failed to fetch'))
    setup()
    expect(await screen.findByRole('link', { name: 'Back to inbox' })).toBeTruthy()
    expect(screen.getByText('Failed to fetch')).toBeTruthy()
  })
})
