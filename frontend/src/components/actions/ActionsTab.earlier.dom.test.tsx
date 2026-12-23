// After a failed or answerless re-run, an action the earlier run proposed says so, in the card and in the
// approval dialog; dry-run and approval keep working as the backend allows.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { approveAction, executeAction, listActions } from '@/lib/api'
import type { EarlierRuns } from '@/lib/earlierAnswer'
import { s7IncidentId } from '@/mocks/s7'
import { APPROVAL, makeAction } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
  approveAction: vi.fn(),
  executeAction: vi.fn(),
}))

const LABEL = 'From the earlier run, started 5 Dec 2026, 19:43:00 IST'
// The fixture action belongs to run inv-1.
const ctx: EarlierRuns = {
  latestId: 'inv-2',
  earlier: { id: 'inv-1', started_at: '2026-12-05T14:13:00Z', model: 'gemini-earlier' },
  runs: undefined,
}

function setup(action: ActionRecord, earlierRuns: EarlierRuns | null) {
  vi.mocked(listActions).mockResolvedValue([action])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} earlierRuns={earlierRuns} />
    </QueryClientProvider>,
  )
  return userEvent.setup()
}

const card = () => screen.findByRole('article', { name: /Rollback deployment on payment/ })

describe('an action from the earlier run', () => {
  it('is labelled in the card, with the earlier run\'s model as its writer', async () => {
    setup(makeAction(), ctx)
    const article = await card()
    expect(within(article).getByText(LABEL)).toBeTruthy()
    expect(within(article).getByText('Written by gemini-earlier')).toBeTruthy()
  })

  it('is labelled in the approval dialog too, and can still be approved', async () => {
    const user = setup(makeAction(), ctx)
    vi.mocked(approveAction).mockResolvedValue(makeAction({ status: 'approved', latest_approval: APPROVAL }))
    vi.mocked(executeAction).mockResolvedValue(makeAction({ status: 'executing', latest_approval: APPROVAL }))
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(LABEL)).toBeTruthy()

    await user.type(within(dialog).getByLabelText(/target name/i), 'payment')
    await user.type(within(dialog).getByLabelText(/reason/i), 'Earlier answer still holds.')
    await user.click(within(dialog).getByRole('button', { name: 'Approve rollback' }))
    expect(approveAction).toHaveBeenCalledTimes(1)
  })
})

describe('no label', () => {
  it('without a failed or answerless re-run', async () => {
    setup(makeAction(), null)
    await card()
    expect(screen.queryByText(/From the earlier run/)).toBeNull()
  })

  it('for an action of the latest run', async () => {
    setup(makeAction({ investigation_id: 'inv-2' }), ctx)
    await card()
    expect(screen.queryByText(/From the earlier run/)).toBeNull()
  })

  it('for an action that does not say which run it belongs to', async () => {
    setup(makeAction({ investigation_id: null }), ctx)
    await card()
    expect(screen.queryByText(/From the earlier run/)).toBeNull()
  })

  it('in the dialog of a latest-run action', async () => {
    const user = setup(makeAction({ investigation_id: 'inv-2' }), ctx)
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    expect(within(await screen.findByRole('dialog')).queryByText(/From the earlier run/)).toBeNull()
  })
})
