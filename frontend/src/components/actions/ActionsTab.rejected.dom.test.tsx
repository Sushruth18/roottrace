// After a person rejects the hypothesis an action was proposed for, the action's own status stays proposed or
// dry_run_done, and the server says it is no longer allowed (still_allowed, not_allowed_reason).
// The card offers neither dry-run nor approval, says why in one line, and does not call the action blocked: it is not.
// The investigation comes from the mock store (rejected there); only the action list is fixed here.
import { render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { listActions, reviewHypothesis } from '@/lib/api'
import { s7IncidentId, s7Investigation } from '@/mocks/s7'
import { makeAction } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
}))

const rank1 = s7Investigation.hypotheses.find((h) => h.rank === 1)!
const LINE = 'The cause was rejected, so this action can no longer run.'

beforeAll(async () => {
  await reviewHypothesis(rank1.id, { verdict: 'reject', note: 'Catalog was quiet.' })
})

function setup(action: ActionRecord) {
  vi.mocked(listActions).mockResolvedValue([action])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
}

const ofRejected = (over: Partial<ActionRecord>) =>
  makeAction({ hypothesis_id: rank1.id, investigation_id: s7Investigation.id, still_allowed: false, not_allowed_reason: LINE, ...over })

describe('an action whose hypothesis was rejected', () => {
  it('offers no dry-run while it is proposed, and says why', async () => {
    setup(ofRejected({ status: 'proposed', dry_run_diff: null, action_hash: null }))
    const card = await screen.findByRole('article')
    expect(await within(card).findByText(LINE)).toBeTruthy()
    expect(within(card).queryByRole('button', { name: 'Request dry-run' })).toBeNull()
    expect(within(card).queryByRole('button', { name: /^Approve/ })).toBeNull()
    expect(within(card).queryByText(/blocked/i)).toBeNull()
  })

  it('offers no approval after a dry-run from before the rejection', async () => {
    setup(ofRejected({ status: 'dry_run_done' }))
    const card = await screen.findByRole('article')
    expect(await within(card).findByText(LINE)).toBeTruthy()
    expect(within(card).queryByRole('button', { name: /^Approve/ })).toBeNull()
    expect(within(card).queryByRole('button', { name: 'Request dry-run' })).toBeNull()
  })

  it('can still be cancelled', async () => {
    setup(ofRejected({ status: 'proposed', dry_run_diff: null, action_hash: null }))
    const card = await screen.findByRole('article')
    await within(card).findByText(LINE)
    expect(within(card).getByRole('button', { name: 'Cancel action' })).toBeTruthy()
  })
})
