// A control that goes away after it was used hands keyboard focus on, instead of dropping it to <body>.
// The API module is mocked: no request is sent anywhere.
import { act, configure, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { ReviewBar } from '@/components/incident/ReviewBar'
import { TooltipProvider } from '@/components/ui/tooltip'
import { decideAction, listActions, listAuditLog, reviewHypothesis, verifyAuditChain } from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId, s7Investigation } from '@/mocks/s7'
import { AuditPage } from '@/pages/AuditPage'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import { APPROVAL, makeAction } from '@/test/actionFixtures'
import type { HypothesisView } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    decideAction: vi.fn(),
    listActions: vi.fn(actual.listActions),
    listAuditLog: vi.fn(),
    reviewHypothesis: vi.fn(),
    verifyAuditChain: vi.fn(),
  }
})
configure({ asyncUtilTimeout: 8000 })

const newClient = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } })
const focused = () => document.activeElement as HTMLElement

function page(path: string, element: React.ReactNode, url: string) {
  const router = createMemoryRouter([{ path, element }], { initialEntries: [url] })
  render(
    <QueryClientProvider client={newClient()}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return userEvent.setup()
}

describe('a saved review', () => {
  const open = s7Investigation.hypotheses.find((h) => h.rank === 1)! as HypothesisView
  const locked = { ...open, status: 'human_rejected', allowed_verdicts: [] } as HypothesisView
  const setup = () => {
    const client = newClient()
    const ui = (h: HypothesisView) => (
      <QueryClientProvider client={client}>
        <ReviewBar incidentId={s7IncidentId} hypothesis={h} />
        <button type="button">Elsewhere</button>
      </QueryClientProvider>
    )
    const view = render(ui(open))
    return { user: userEvent.setup(), refetched: () => view.rerender(ui(locked)) }
  }
  const reject = async (user: ReturnType<typeof userEvent.setup>) => {
    vi.mocked(reviewHypothesis).mockResolvedValue({ hypothesis: locked })
    await user.click(screen.getByRole('button', { name: 'Reject' }))
    await user.type(screen.getByLabelText('Note (required)'), 'Quiet.')
    await user.click(screen.getByRole('button', { name: 'Reject hypothesis 1' }))
    await waitFor(() => expect(screen.queryByLabelText('Note (required)')).toBeNull())
  }

  it('focuses the text that says what was decided', async () => {
    const { user, refetched } = setup()
    await reject(user)
    refetched()
    expect(focused()).toBe(screen.getByText(/^You rejected hypothesis 1\./))
  })

  it('leaves focus alone when the person has moved on', async () => {
    const { user, refetched } = setup()
    await reject(user)
    screen.getByRole('button', { name: 'Elsewhere' }).focus()
    refetched()
    expect(focused().textContent).toBe('Elsewhere')
  })
})

describe('a decision about an action', () => {
  const blocked = makeAction({ status: 'blocked', latest_approval: { ...APPROVAL, decision: 'block', typed_target: null } })
  const setup = () => {
    vi.mocked(listActions).mockResolvedValue([makeAction()])
    const client = newClient()
    render(
      <QueryClientProvider client={client}>
        <ActionsTab incidentId={s7IncidentId} />
      </QueryClientProvider>,
    )
    return { client, user: userEvent.setup() }
  }

  it('focuses the record of it', async () => {
    const { user } = setup()
    vi.mocked(decideAction).mockImplementation(async () => {
      vi.mocked(listActions).mockResolvedValue([blocked])
      return blocked
    })
    await user.click(await screen.findByRole('button', { name: 'Block action' }))
    await user.type(screen.getByLabelText(/reason to block/i), 'Wrong service.')
    await user.click(screen.getByRole('button', { name: 'Confirm block' }))
    const record = await screen.findByRole('region', { name: 'Decision' })
    expect(focused()).toBe(within(record).getByText(/^Blocked/, { selector: 'p' }))
  })

  it("does not take focus for someone else's decision", async () => {
    const { client } = setup()
    await screen.findByRole('button', { name: 'Block action' })
    act(() => void client.setQueryData(queryKeys.actions(s7IncidentId), [blocked]))
    await screen.findByRole('region', { name: 'Decision' })
    expect(focused()).toBe(document.body)
  })
})

describe('the Audit page', () => {
  beforeEach(() => {
    vi.mocked(verifyAuditChain).mockResolvedValue({ valid: true, checked_entries: 3, broken_at_id: null })
    vi.mocked(listAuditLog).mockResolvedValue([])
  })

  it('"Close entry" goes to the page heading', async () => {
    const user = page('/audit', <AuditPage />, '/audit?entry=4')
    await user.click(await screen.findByRole('button', { name: 'Close entry' }))
    expect(screen.queryByRole('button', { name: 'Close entry' })).toBeNull()
    expect(focused()).toBe(screen.getByRole('heading', { level: 1 }))
  })

  it('"Clear filters" goes to the first filter', async () => {
    const user = page('/audit', <AuditPage />, '/audit?q=zzz')
    await user.click(await screen.findByRole('button', { name: 'Clear filters' }))
    expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull()
    expect(focused()).toBe(screen.getByRole('combobox', { name: 'Who' }))
  })
})

describe('the Signals tab', () => {
  it('"Clear filters" goes to the tab\'s heading', async () => {
    const user = page('/incidents/:id', <IncidentWorkspacePage />, `/incidents/${s7IncidentId}?tab=signals&service=inventory`)
    await user.click(await screen.findByRole('button', { name: 'Clear filters' }))
    expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull()
    expect(focused().closest('h2')?.textContent).toBe('Signals')
  }, 20_000)
})
