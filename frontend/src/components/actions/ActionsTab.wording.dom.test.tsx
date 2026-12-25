// What the Actions tab says after a person decided: one badge for the approval, the expired state, a refused run's
// next step, the wrapped dry-run lines, where Cancel stands, and "Confirmed by remediation" said once.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { ActionTile } from '@/components/incident/ActionTile'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId } from '@/mocks/s7'
import { APPROVAL, DRY_RUN_DIFF, EXECUTED, LONG_PAST, makeAction, verification } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

const REQUIRES = 'Requires human approval'
const APPROVED = 'Approved by a person'
const FAR_AHEAD = '2099-01-01T00:00:00Z'

function setup(over: Partial<ActionRecord>, view: 'tab' | 'tile' = 'tab') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(queryKeys.actions(s7IncidentId), [makeAction(over)])
  return render(
    <QueryClientProvider client={client}>
      {view === 'tab' ? <ActionsTab incidentId={s7IncidentId} /> : <ActionTile incidentId={s7IncidentId} onOpenActions={() => {}} />}
    </QueryClientProvider>,
  )
}

const approved = (expiresAt: string): Partial<ActionRecord> => ({
  status: 'approved',
  latest_approval: { ...APPROVAL, expires_at: expiresAt },
})
const verified: Partial<ActionRecord> = {
  ...EXECUTED,
  status: 'verified',
  verified_at: '2026-12-13T13:51:15Z',
  latest_approval: APPROVAL,
  verification: verification({ outcome: 'verified', finished_at: '2026-12-13T13:51:15Z', reason: 'payment healthy for 30 s' }),
}
const refused: Partial<ActionRecord> = {
  status: 'failed',
  latest_approval: APPROVAL,
  result: { outcome: 'refused', code: 'stale_approval', reason: 'payment is no longer at revision 28', replayed: false, duration_s: null },
}

describe('fix 1: the approval badge follows the decision', () => {
  it.each<[string, Partial<ActionRecord>, string | null]>([
    ['proposed', { status: 'proposed', dry_run_diff: null }, REQUIRES],
    ['dry-run done', { status: 'dry_run_done' }, REQUIRES],
    ['approved', approved(FAR_AHEAD), APPROVED],
    ['executing', { status: 'executing', latest_approval: APPROVAL }, APPROVED],
    ['checking', { ...EXECUTED, status: 'executed', latest_approval: APPROVAL, verification: verification() }, APPROVED],
    ['verified', verified, APPROVED],
    ['refused', refused, APPROVED],
    ['blocked', { status: 'blocked' }, null],
    ['cancelled', { status: 'cancelled' }, null],
    // Approved first, then cancelled before it started: neither badge.
    ['cancelled after an approval', { status: 'cancelled', latest_approval: { ...APPROVAL, decision: 'cancel' } }, null],
  ])('%s', (_name, over, badge) => {
    setup(over)
    for (const text of [REQUIRES, APPROVED]) {
      expect(screen.queryAllByText(text), text).toHaveLength(text === badge ? 1 : 0)
    }
  })
})

describe('fix 2: an expired approval is not "Approved"', () => {
  const badges = (root: HTMLElement) => [...root.querySelectorAll('[data-slot="badge"]')].map((b) => b.textContent)

  it.each(['tab', 'tile'] as const)('says "Approval expired" on the %s', (view) => {
    const { container } = setup(approved(LONG_PAST), view)
    expect(badges(container)).toContain('Approval expired')
    expect(badges(container)).not.toContain('Approved')
  })

  it.each(['tab', 'tile'] as const)('still says "Approved" while it holds, on the %s', (view) => {
    const { container } = setup(approved(FAR_AHEAD), view)
    expect(badges(container)).toContain('Approved')
    expect(badges(container)).not.toContain('Approval expired')
  })
})

describe('fix 3: a refused run', () => {
  it('says nothing was changed as its own sentence, and gives a real next step', () => {
    setup(refused)
    const band = screen.getByRole('region', { name: 'Outcome' })
    expect(within(band).getByText('Nothing was changed in the cluster.')).toBeTruthy()
    const next = within(band).getByText(/^Next step:/).closest('p')!
    expect(next.textContent).toBe('Next step: choose Re-run investigation to get a new suggestion.')
  })

  it('does not say nothing was changed when the run may have changed something', () => {
    setup({ ...refused, result: { outcome: 'failed', code: 'timeout', reason: 'timed out', replayed: false, duration_s: null } })
    const text = screen.getByRole('region', { name: 'Outcome' }).textContent
    expect(text).not.toContain('Nothing was changed')
    expect(text).toContain('The change may have been applied.')
  })
})

describe('fix 4: long dry-run lines', () => {
  const LONG = `+ annotation roottrace.io/action-id: ${'36bad4e1-e271-463d-8e6a-acd1642cd62b'.repeat(4)}`
  const expectWrapped = (line: HTMLElement) => {
    expect(line.className).toMatch(/whitespace-pre-wrap/)
    expect(line.className).toMatch(/wrap-anywhere/)
    expect(line.closest('[data-scroll-box]')).toBeNull()
  }

  it('wrap on the card and in the approval dialog', async () => {
    setup({ dry_run_diff: { ...DRY_RUN_DIFF, changes: [LONG] } })
    expectWrapped(screen.getByText(LONG))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Approve rollback' }))
    expectWrapped(within(await screen.findByRole('dialog')).getByText(LONG))
  })
})

describe('fix 5: Cancel action on the expired screen', () => {
  it('is an outlined button, the first thing after the message, not pushed to the right', () => {
    setup(approved(LONG_PAST))
    const box = screen.getByRole('region', { name: 'Approval expired' })
    const cancel = screen.getByRole('button', { name: 'Cancel action' })
    expect(cancel.getAttribute('data-variant')).toBe('line')
    expect(box.nextElementSibling?.contains(cancel)).toBe(true)
    expect(cancel.closest('[class*="ml-auto"]')).toBeNull()
  })
})

describe('fix 7: "Confirmed by remediation" on the finished screen', () => {
  it('is said once, in the big band', () => {
    const { container } = setup(verified)
    expect(container.textContent?.match(/confirmed by remediation/gi)).toHaveLength(1)
    expect(screen.getByRole('region', { name: 'Finished' }).textContent).toMatch(/confirmed by remediation/i)
    expect(within(screen.getByRole('region', { name: 'Execution progress' })).getByRole('status').textContent).toBe('The check passed.')
  })
})
