// How each ?mock= scenario ends when the person dry-runs, approves and starts the action.
// Only the verification scenarios (not_verified, unknown, fail, silent-verify) and the ones where the
// action never starts end differently; every other scenario, about runs, the audit log or nothing at all,
// ends in verified.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { s7ProposedAction } from '@/mocks/s7'

type Ending =
  | { status: 'verified'; outcome: 'verified' }
  | { status: 'verification_failed'; outcome: 'not_verified' | 'unknown' }
  | { status: 'executed'; outcome: 'no record' }
  | { status: 'failed' }
  | { status: 'dry_run_done' | 'approved'; never: 'approve refused' | 'execute refused' }

const ENDINGS: [scenario: string | null, ending: Ending][] = [
  [null, { status: 'verified', outcome: 'verified' }],
  ['verified', { status: 'verified', outcome: 'verified' }],
  // Verification scenarios.
  ['not_verified', { status: 'verification_failed', outcome: 'not_verified' }],
  ['unknown', { status: 'verification_failed', outcome: 'unknown' }],
  ['fail', { status: 'failed' }],
  ['silent-verify', { status: 'executed', outcome: 'no record' }],
  // The action never starts.
  ['refuse', { status: 'dry_run_done', never: 'approve refused' }],
  ['refuse-execute', { status: 'approved', never: 'execute refused' }],
  ['expired-approval', { status: 'approved', never: 'execute refused' }],
  // The start's answer is lost, but the action did start and recovers.
  ['lost-execute', { status: 'verified', outcome: 'verified' }],
  // Not about the action at all.
  ['run', { status: 'verified', outcome: 'verified' }],
  ['run-failed', { status: 'verified', outcome: 'verified' }],
  ['run-degraded', { status: 'verified', outcome: 'verified' }],
  ['run-lost', { status: 'verified', outcome: 'verified' }],
  ['rerun-failed', { status: 'verified', outcome: 'verified' }],
  ['audit-broken', { status: 'verified', outcome: 'verified' }],
  ['audit-long', { status: 'verified', outcome: 'verified' }],
]

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

async function playThrough(scenario: string | null): Promise<Ending> {
  vi.resetModules()
  window.history.replaceState({}, '', `/incidents/INC-0017${scenario === null ? '' : `?mock=${scenario}`}`)
  const store = await import('@/mocks/store')
  const id = s7ProposedAction.id

  await store.mockDryRunAction(id)
  await vi.advanceTimersByTimeAsync(1000)
  const approved = await store
    .mockApproveAction(id, { typed_target: 'payment', reason: 'Confirmed.' })
    .then(() => true, () => false)
  if (!approved) return { status: 'dry_run_done', never: 'approve refused' }

  const answered = await store.mockExecuteAction(id).then(
    () => 'started',
    (err: unknown) => ((err as Error).name === 'ApiError' ? 'refused' : 'no answer'),
  )
  // Far past the verification timeout and any time the network is down.
  await vi.advanceTimersByTimeAsync(10 * 60_000)
  const action = (await store.mockListActions(s7ProposedAction.incident_id)).find((a) => a.id === id)!

  if (answered === 'refused' && action.status === 'approved') return { status: 'approved', never: 'execute refused' }
  if (action.status === 'failed') return { status: 'failed' }
  const outcome = action.verification?.outcome
  if (action.status === 'executed' && action.verification === null) return { status: 'executed', outcome: 'no record' }
  if (action.status === 'verified' && outcome === 'verified') return { status: 'verified', outcome }
  if (action.status === 'verification_failed' && (outcome === 'not_verified' || outcome === 'unknown')) {
    return { status: 'verification_failed', outcome }
  }
  throw new Error(`stuck in ${action.status}, verification outcome ${String(outcome)}`)
}

describe('how each ?mock= scenario ends after approval', () => {
  it.each(ENDINGS)('?mock=%s', async (scenario, expected) => {
    expect(await playThrough(scenario)).toEqual(expected)
  })
})
