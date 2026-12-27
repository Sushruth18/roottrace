// What a filter leaves is announced: each list says it in a status region that is on the page before the change.
// The API module is mocked: no request is sent anywhere.
import { configure, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'

import real from '../../../eval/reports/2026-12-10/results.json'
import { RunTable } from '@/components/evaluation/RunTable'
import { TooltipProvider } from '@/components/ui/tooltip'
import { listAuditLog, verifyAuditChain } from '@/lib/api'
import { validateEvalResults } from '@/lib/evalValidation'
import { s7IncidentId } from '@/mocks/s7'
import { AuditPage } from '@/pages/AuditPage'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import type { AuditLogEntry } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listAuditLog: vi.fn(),
  verifyAuditChain: vi.fn(),
}))
configure({ asyncUtilTimeout: 8000 })

beforeEach(() => {
  // jsdom has neither; Radix Select needs them to open its menu.
  Element.prototype.hasPointerCapture = vi.fn(() => false)
  Element.prototype.releasePointerCapture = vi.fn()
})

function page(path: string, element: React.ReactNode, url: string) {
  const router = createMemoryRouter([{ path, element }], { initialEntries: [url] })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { router, user: userEvent.setup() }
}
/** The status region with this text. */
const region = (text: RegExp) => screen.getAllByRole('status').find((el) => text.test(el.textContent ?? ''))

it('Signals: the count, in the same region before and after a filter', async () => {
  const { user } = page('/incidents/:id', <IncidentWorkspacePage />, `/incidents/${s7IncidentId}?tab=signals`)
  await screen.findByText(/^\d+ signals\. Times are IST\.$/)
  const status = region(/signals\. Times/)
  expect(status).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Cited only' }))
  await waitFor(() => expect(status!.textContent).toMatch(/^\d+ of \d+ signals match\./))
  expect(status!.isConnected).toBe(true)
}, 20_000)

it('Audit: the count and "No entries match", in the same region', async () => {
  const entry = (id: number): AuditLogEntry => ({
    id,
    at: '2026-12-13T13:00:00Z',
    actor: 'system',
    event: 'alert.received',
    entity: 'alert',
    entity_id: `a${id}`,
    payload: {},
    prev_hash: 'p',
    hash: 'h',
    actor_user_id: null,
  })
  vi.mocked(verifyAuditChain).mockResolvedValue({ valid: true, checked_entries: 2, broken_at_id: null })
  vi.mocked(listAuditLog).mockImplementation(async (f = {}) => (f.q ? [] : [entry(2), entry(1)]))
  const { router } = page('/audit', <AuditPage />, '/audit')
  await screen.findByText('2 entries loaded')
  const status = region(/^2 entries loaded$/)
  expect(status).toBeTruthy()
  await router.navigate('/audit?q=zzz')
  await waitFor(() => expect(status!.textContent).toBe('No entries match these filters.'))
  expect(status!.isConnected).toBe(true)
})

it('the run table: how many are left, and none', async () => {
  const report = validateEvalResults(structuredClone(real))
  if (!report.ok) throw new Error(report.error)
  const runs = report.data.runs.filter((run) => run.status === 'answered')
  render(<RunTable runs={runs} />)
  const user = userEvent.setup()
  const status = screen.getByRole('status')
  expect(status.textContent).toBe(`${runs.length} of ${runs.length} runs shown.`)
  await user.click(screen.getByRole('combobox', { name: 'Filter runs by status' }))
  await user.click(await screen.findByRole('option', { name: 'failed' }))
  expect(status.isConnected).toBe(true)
  expect(status.textContent).toBe('No runs match these filters.')
}, 20_000)
