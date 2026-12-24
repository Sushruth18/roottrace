import { describe, expect, it } from 'vitest'

import {
  actionPhase,
  approvalConditions,
  canApprove,
  canBlock,
  canCancel,
  canRequestDryRun,
  countdown,
  dryRunRefusal,
  dryRunReturned,
  approvalExpiry,
  healthyFor,
  isConfirmedByRemediation,
  verificationSilentSince,
} from '@/lib/actionState'
import {
  ACTION_HASH,
  APPROVAL,
  EXECUTED,
  LONG_PAST,
  makeAction,
  verification,
} from '@/test/actionFixtures'
import type { ActionStatus } from '@/types/api'

const ready = { openedHash: ACTION_HASH, typedTarget: 'payment', reason: 'Confirmed.' }

describe('approvalConditions', () => {
  it('is satisfied only when the dry-run, the typed name and the reason all hold', () => {
    const conds = approvalConditions({ action: makeAction(), ...ready })
    expect(conds.map((c) => c.met)).toEqual([true, true, true])
    expect(canApprove(conds)).toBe(true)
  })

  it('stays open while the dry-run has not returned', () => {
    for (const status of ['proposed', 'approved', 'blocked'] as ActionStatus[]) {
      const conds = approvalConditions({ action: makeAction({ status }), ...ready })
      expect(canApprove(conds), status).toBe(false)
      expect(conds.find((c) => c.id === 'dry-run')?.met).toBe(false)
    }
    const noHash = makeAction({ action_hash: null })
    expect(canApprove(approvalConditions({ action: noHash, ...ready, openedHash: null }))).toBe(false)
    const noDiff = makeAction({ dry_run_diff: null })
    expect(canApprove(approvalConditions({ action: noDiff, ...ready }))).toBe(false)
  })

  it('is not for this exact action once the hash differs from the one the dialog opened on', () => {
    const changed = makeAction({ action_hash: 'f'.repeat(64) })
    const conds = approvalConditions({ action: changed, ...ready })
    expect(conds.find((c) => c.id === 'dry-run')?.met).toBe(false)
    expect(canApprove(conds)).toBe(false)
  })

  it('a refused dry-run is not a returned dry-run', () => {
    const refused = makeAction({
      status: 'proposed',
      action_hash: null,
      dry_run_diff: { refused: 'deployment_not_allowed', reason: 'not a ShopLite service' },
    })
    expect(dryRunReturned(refused)).toBe(false)
    expect(dryRunRefusal(refused)).toEqual({
      code: 'deployment_not_allowed',
      reason: 'not a ShopLite service',
    })
    expect(dryRunRefusal(makeAction())).toBeNull()
  })

  it('needs the target typed exactly: near misses do not match', () => {
    for (const typed of ['', 'Payment', 'PAYMENT', 'payment ', ' payment', 'pay ment', 'paymen', 'payment2']) {
      const conds = approvalConditions({ action: makeAction(), ...ready, typedTarget: typed })
      expect(conds.find((c) => c.id === 'target')?.met, JSON.stringify(typed)).toBe(false)
      expect(canApprove(conds), JSON.stringify(typed)).toBe(false)
    }
  })

  it('needs a reason that is not blank', () => {
    for (const reason of ['', ' ', '\n\t  ']) {
      const conds = approvalConditions({ action: makeAction(), ...ready, reason })
      expect(conds.find((c) => c.id === 'reason')?.met, JSON.stringify(reason)).toBe(false)
      expect(canApprove(conds)).toBe(false)
    }
  })

  it('words each missing condition', () => {
    const conds = approvalConditions({
      action: makeAction(),
      openedHash: ACTION_HASH,
      typedTarget: '',
      reason: '',
    })
    expect(conds.filter((c) => !c.met).map((c) => c.label)).toEqual([
      'Type the target name exactly',
      'Write a reason',
    ])
  })
})

describe('what a person can still do', () => {
  const cases: [ActionStatus, { dryRun: boolean; block: boolean; cancel: boolean }][] = [
    ['proposed', { dryRun: true, block: true, cancel: true }],
    ['dry_run_done', { dryRun: false, block: true, cancel: true }],
    ['approved', { dryRun: false, block: false, cancel: true }],
    ['executing', { dryRun: false, block: false, cancel: false }],
    ['executed', { dryRun: false, block: false, cancel: false }],
    ['verified', { dryRun: false, block: false, cancel: false }],
    ['verification_failed', { dryRun: false, block: false, cancel: false }],
    ['failed', { dryRun: false, block: false, cancel: false }],
    ['blocked', { dryRun: false, block: false, cancel: false }],
    ['cancelled', { dryRun: false, block: false, cancel: false }],
  ]
  it.each(cases)('%s', (status, want) => {
    const a = makeAction({ status })
    expect({ dryRun: canRequestDryRun(a), block: canBlock(a), cancel: canCancel(a) }).toEqual(want)
  })
})

describe('actionPhase', () => {
  it('follows the backend status only; there is no verifying status, so it reads executed + no outcome', () => {
    expect(actionPhase(makeAction({ status: 'approved' }))).toBe('approved')
    expect(actionPhase(makeAction({ status: 'executing' }))).toBe('executing')
    expect(
      actionPhase(makeAction({ status: 'executed', ...EXECUTED, verification: verification() })),
    ).toBe('verifying')
    // Executed but verification has not been written yet: still verifying, never an outcome.
    expect(actionPhase(makeAction({ status: 'executed', ...EXECUTED, verification: null }))).toBe(
      'verifying',
    )
  })

  it('maps the verification outcome to not_verified and unknown, and a failed execute to failed', () => {
    const base = { ...EXECUTED, verified_at: null }
    expect(
      actionPhase(
        makeAction({
          ...base,
          status: 'verification_failed',
          verification: verification({ outcome: 'not_verified' }),
        }),
      ),
    ).toBe('not_verified')
    expect(
      actionPhase(
        makeAction({
          ...base,
          status: 'verification_failed',
          verification: verification({ outcome: 'unknown' }),
        }),
      ),
    ).toBe('unknown')
    expect(actionPhase(makeAction({ status: 'failed', ...base }))).toBe('failed')
  })
})

describe('isConfirmedByRemediation (the only green)', () => {
  const verified = makeAction({
    status: 'verified',
    ...EXECUTED,
    verified_at: '2026-12-13T13:51:15Z',
    verification: verification({ outcome: 'verified', finished_at: '2026-12-13T13:51:15Z' }),
  })

  it('needs status verified, outcome verified and a verified_at', () => {
    expect(isConfirmedByRemediation(verified)).toBe(true)
    expect(actionPhase(verified)).toBe('verified')
  })

  it('is never true for not_verified, unknown, failed or a half-written record', () => {
    const variants = [
      makeAction({ ...verified, status: 'verification_failed', verified_at: null, verification: verification({ outcome: 'not_verified' }) }),
      makeAction({ ...verified, status: 'verification_failed', verified_at: null, verification: verification({ outcome: 'unknown' }) }),
      makeAction({ ...verified, status: 'failed', verified_at: null }),
      makeAction({ ...verified, verification: verification({ outcome: 'unknown' }) }),
      makeAction({ ...verified, verification: verification({ outcome: null }) }),
      makeAction({ ...verified, verified_at: null }),
      makeAction({ ...verified, verification: null }),
      makeAction({ ...verified, status: 'executed' }),
    ]
    for (const a of variants) expect(isConfirmedByRemediation(a)).toBe(false)
    // A "verified" status the record does not back is read as unknown, not as success.
    expect(actionPhase(variants[3])).toBe('unknown')
  })
})

describe('countdown', () => {
  const started = Date.parse('2026-12-13T13:48:39Z')
  const deadline = '2026-12-13T13:53:39Z'

  it('counts down to deadline_at', () => {
    const v = verification({ deadline_at: deadline })
    expect(countdown(v, started)).toEqual({ remainingS: 300, expired: false })
    expect(countdown(v, started + 299_000)).toEqual({ remainingS: 1, expired: false })
  })

  it('reads zero and expired at and after the deadline, and still leaves the phase to the backend', () => {
    const v = verification({ deadline_at: deadline })
    expect(countdown(v, started + 300_000)).toEqual({ remainingS: 0, expired: true })
    expect(countdown(v, started + 900_000)).toEqual({ remainingS: 0, expired: true })
    const a = makeAction({ status: 'executed', ...EXECUTED, verification: v })
    expect(actionPhase(a)).toBe('verifying')
  })

  it('never shows more than the verification window, even with the browser clock behind the server', () => {
    // INC-0019: deadline_at - started_at is 300 s, and the page read 5:01.
    const v = verification({ started_at: '2026-12-13T13:48:39Z', deadline_at: deadline, timeout_s: 300 })
    expect(countdown(v, started - 800)?.remainingS).toBe(300)
    expect(countdown(v, started - 60_000)?.remainingS).toBe(300)
    // Without timeout_s the window is deadline_at - started_at.
    const noTimeout = verification({ started_at: '2026-12-13T13:48:39Z', deadline_at: deadline, timeout_s: null })
    expect(countdown(noTimeout, started - 800)?.remainingS).toBe(300)
  })

  it('is null without a deadline', () => {
    expect(countdown(verification({ deadline_at: null }), started)).toBeNull()
    expect(countdown(null, started)).toBeNull()
    expect(countdown(verification({ deadline_at: LONG_PAST }), started)?.expired).toBe(true)
  })
})

describe('healthyFor (from the backend\'s samples, never the browser clock)', () => {
  const since = '2026-12-13T13:49:00Z'
  const sampleAt = (at: string) => ({ at, service: 'payment', err_ratio: 0, p95_s: 0.08, alerts: [] })

  it('counts from healthy_since to the newest sample', () => {
    const v = verification({
      healthy_since: since,
      samples: [sampleAt('2026-12-13T13:49:00Z'), sampleAt('2026-12-13T13:49:10Z'), sampleAt('2026-12-13T13:49:04Z')],
    })
    expect(healthyFor(v)).toEqual({ seconds: 10, of: 30 })
  })

  it('does not grow while no new sample arrives, however much time passes', () => {
    const v = verification({ healthy_since: since, samples: [sampleAt('2026-12-13T13:49:10Z')] })
    // No clock argument at all: the same record always gives the same answer.
    expect(healthyFor.length).toBe(1)
    expect(healthyFor(v)).toEqual({ seconds: 10, of: 30 })
  })

  it('stops at the deadline: a sample after it adds nothing', () => {
    const v = verification({
      healthy_since: since,
      deadline_at: '2026-12-13T13:49:20Z',
      samples: [sampleAt('2026-12-13T13:49:50Z')],
    })
    expect(healthyFor(v)).toEqual({ seconds: 20, of: 30 })
  })

  it('is capped at the stable window', () => {
    const v = verification({ healthy_since: since, samples: [sampleAt('2026-12-13T13:52:00Z')] })
    expect(healthyFor(v)).toEqual({ seconds: 30, of: 30 })
  })

  it('is null without healthy_since, a stable window or a dated sample', () => {
    expect(healthyFor(verification({ healthy_since: null }))).toBeNull()
    expect(healthyFor(verification({ healthy_since: since, stable_s: null }))).toBeNull()
    expect(healthyFor(verification({ healthy_since: since, samples: [] }))).toBeNull()
    expect(healthyFor(null)).toBeNull()
  })
})

describe('approvalExpiry (the server\'s answer wins over the browser clock)', () => {
  const approved = makeAction({ status: 'approved', latest_approval: APPROVAL })
  const before = Date.parse(APPROVAL.expires_at) - 1000
  const after = Date.parse(APPROVAL.expires_at) + 1000

  it('is not expired before expires_at', () => {
    expect(approvalExpiry(approved, before, null)).toEqual({ expired: false, at: APPROVAL.expires_at, by: null })
  })

  it('is expired by the clock at and after expires_at', () => {
    expect(approvalExpiry(approved, Date.parse(APPROVAL.expires_at), null).expired).toBe(true)
    expect(approvalExpiry(approved, after, null)).toEqual({ expired: true, at: APPROVAL.expires_at, by: 'clock' })
  })

  it.each(['approval_token_expired', 'approval_token_invalid'])(
    'is expired when the server says %s, even if the clock says there is time left',
    (code) => {
      expect(approvalExpiry(approved, before, code)).toEqual({ expired: true, at: APPROVAL.expires_at, by: 'server' })
    },
  )

  it('ignores other refusals', () => {
    expect(approvalExpiry(approved, before, 'invalid_transition').expired).toBe(false)
  })

  it('only applies to an approved action', () => {
    const executing = makeAction({ status: 'executing', latest_approval: APPROVAL })
    expect(approvalExpiry(executing, after, null).expired).toBe(false)
    expect(approvalExpiry(executing, after, 'approval_token_expired').expired).toBe(false)
  })

  it('without expires_at, only the server can say it expired', () => {
    const noExpiry = makeAction({ status: 'approved', latest_approval: { ...APPROVAL, expires_at: null } })
    expect(approvalExpiry(noExpiry, after, null).expired).toBe(false)
    expect(approvalExpiry(noExpiry, after, 'approval_token_expired')).toEqual({ expired: true, at: null, by: 'server' })
  })
})

describe('verificationSilentSince', () => {
  const executedAt = Date.parse(EXECUTED.executed_at)
  const executed = (over = {}) => makeAction({ status: 'executed', ...EXECUTED, verification: null, ...over })

  it('is null for the first 60 s after execution', () => {
    expect(verificationSilentSince(executed(), executedAt + 59_999)).toBeNull()
  })

  it('names the execution time once 60 s have passed with no verification record', () => {
    expect(verificationSilentSince(executed(), executedAt + 60_000)).toBe(EXECUTED.executed_at)
  })

  it('is null once any verification record exists', () => {
    expect(verificationSilentSince(executed({ verification: verification() }), executedAt + 600_000)).toBeNull()
  })

  it('is null without executed_at, or for an action that is not verifying', () => {
    expect(verificationSilentSince(executed({ executed_at: null }), executedAt + 600_000)).toBeNull()
    expect(verificationSilentSince(makeAction({ status: 'executing', ...EXECUTED }), executedAt + 600_000)).toBeNull()
  })
})
