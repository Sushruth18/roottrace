// The backend sets verified_at only when the check passed (executor/verify_job.py: "only then"). A check
// that ended not verified or unknown has verified_at null and says when it ended in verification.finished_at,
// so the Timeline reads that moment for it instead of leaving the end of the check out.
import { describe, expect, it } from 'vitest'

import { buildTimeline, type TimelineEntry } from '@/lib/timeline'
import { liveAction, liveAlerts, liveChangeEvidence, liveInvestigation } from '@/test/liveTimeline'
import type { ActionRecord } from '@/types/api'

const ENDED = '2026-12-13T13:52:01.250000Z'

const ended = (outcome: 'not_verified' | 'unknown' | null, finishedAt: string | null) =>
  ({
    ...liveAction,
    status: outcome ? 'verification_failed' : 'verifying',
    verified_at: null,
    verification: {
      ...liveAction.verification!,
      outcome,
      finished_at: finishedAt,
      reason: outcome === 'unknown' ? 'no series for gateway' : 'order still above 5%',
      hypothesis_status: outcome ? 'remediation_inconclusive' : null,
    },
  }) as unknown as ActionRecord

const build = (action: ActionRecord) =>
  buildTimeline({ alerts: liveAlerts, investigation: liveInvestigation, actions: [action], evidence: [liveChangeEvidence] })

const ends = (entries: TimelineEntry[]) => entries.filter((e) => /^action-verified/.test(e.id))

describe('the end of a check that did not pass', () => {
  it('is on the Timeline at the moment the check ended, as not verified', () => {
    const [end] = ends(build(ended('not_verified', ENDED)))
    expect(end).toBeDefined()
    expect(end.at).toBe(ENDED)
    expect(end.headline).toBe('Rollback not verified on payment')
    expect(end.tone).toBe('warning')
    expect(end.details?.join(' | ')).toContain('order still above 5%')
  })

  it('is on the Timeline as inconclusive when the outcome is unknown', () => {
    const [end] = ends(build(ended('unknown', ENDED)))
    expect(end?.headline).toBe('Rollback check inconclusive on payment')
    expect(end?.at).toBe(ENDED)
  })

  it('is not there while the check is still running', () => {
    expect(ends(build(ended(null, null)))).toEqual([])
  })
})
