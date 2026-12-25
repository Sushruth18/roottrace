// The one row of steps on the Actions tab: which step an action stands at, from the backend's record only.
import { describe, expect, it } from 'vitest'

import { actionBand, actionSteps, actionsInOrder } from '@/lib/actionSteps'
import { APPROVAL, EXECUTED, makeAction, verification } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

const ended = (outcome: 'verified' | 'not_verified' | 'unknown'): Partial<ActionRecord> => ({
  ...EXECUTED,
  status: outcome === 'verified' ? 'verified' : 'verification_failed',
  verified_at: outcome === 'verified' ? '2026-12-13T13:51:15Z' : null,
  latest_approval: APPROVAL,
  verification: verification({ outcome }),
})
const here = (over: Partial<ActionRecord>) => actionSteps(makeAction(over)).find((s) => s.here)!

describe('the five steps', () => {
  it('are always the same, in order, and exactly one is where it stands', () => {
    for (const status of ['proposed', 'dry_run_done', 'approved', 'executing', 'executed', 'verified', 'verification_failed', 'failed', 'blocked', 'cancelled'] as const) {
      const steps = actionSteps(makeAction({ status }))
      expect(steps.map((s) => s.label)).toEqual(['Dry-run', 'Approval', 'Running', 'Checking', 'Result'])
      expect(steps.filter((s) => s.here)).toHaveLength(1)
    }
  })

  it.each<[string, Partial<ActionRecord>, string, string]>([
    ['proposed', { status: 'proposed', dry_run_diff: null }, 'Dry-run', 'current'],
    ['dry-run done', { status: 'dry_run_done' }, 'Approval', 'current'],
    ['approved', { status: 'approved', latest_approval: APPROVAL }, 'Approval', 'current'],
    ['executing', { status: 'executing' }, 'Running', 'current'],
    ['executed, being checked', { status: 'executed', ...EXECUTED, verification: verification() }, 'Checking', 'current'],
    ['verified', ended('verified'), 'Result', 'done'],
    ['not verified', ended('not_verified'), 'Result', 'degraded'],
    ['unknown', ended('unknown'), 'Result', 'degraded'],
    ['failed', { status: 'failed' }, 'Running', 'failed'],
    ['blocked before a dry-run', { status: 'blocked', dry_run_diff: null }, 'Dry-run', 'skipped'],
    ['blocked after one', { status: 'blocked' }, 'Approval', 'skipped'],
    ['cancelled after one', { status: 'cancelled' }, 'Approval', 'skipped'],
    ['blocked after a refused dry-run', { status: 'blocked', dry_run_diff: { refused: 'x' } }, 'Dry-run', 'skipped'],
  ])('%s stands at %s', (_name, over, label, state) => {
    expect(here(over)).toMatchObject({ label, state })
  })

  it('marks everything before as done and everything after as waiting', () => {
    expect(actionSteps(makeAction({ status: 'executing' })).map((s) => s.state)).toEqual(['done', 'done', 'current', 'waiting', 'waiting'])
    expect(actionSteps(makeAction({ status: 'failed' })).map((s) => s.state)).toEqual(['done', 'done', 'failed', 'waiting', 'waiting'])
  })

  it('does not take a verified status the record does not back', () => {
    const steps = actionSteps(makeAction({ ...ended('verified'), verification: verification({ outcome: 'unknown' }) }))
    expect(steps.at(-1)).toMatchObject({ state: 'degraded', note: 'unknown' })
  })
})

describe('the band', () => {
  it('is the sky only for a verified fix', () => {
    const tone = (over: Partial<ActionRecord>) => actionBand(makeAction(over))
    expect(tone(ended('verified'))).toBe('sky')
    expect(tone(ended('not_verified'))).toBe('amber')
    expect(tone(ended('unknown'))).toBe('amber')
    expect(tone({ status: 'failed' })).toBe('coral')
    expect(tone({ status: 'blocked' })).toBe('fog')
    expect(tone({ status: 'cancelled' })).toBe('fog')
    for (const status of ['proposed', 'dry_run_done', 'approved', 'executing', 'executed'] as const) expect(tone({ status })).toBe('sun')
  })
})

describe('several actions', () => {
  it('keep their order, with a verified one first', () => {
    const a = makeAction({ id: 'a', status: 'blocked' })
    const b = makeAction({ id: 'b' })
    const c = makeAction({ id: 'c', ...ended('verified') })
    expect(actionsInOrder([a, b, c]).map((x) => x.id)).toEqual(['c', 'a', 'b'])
    expect(actionsInOrder([a, b]).map((x) => x.id)).toEqual(['a', 'b'])
  })
})
