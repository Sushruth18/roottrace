import { describe, expect, it } from 'vitest'

import { buildTimeline, formatGap, withGaps, type TimelineEntry } from '@/lib/timeline'
import {
  liveAction,
  liveAlerts,
  liveChangeEvidence,
  liveInvestigation,
  SK,
} from '@/test/liveTimeline'
import type { ActionRecord, Investigation } from '@/types/api'

const build = (over: { investigation?: Investigation | null; actions?: ActionRecord[] | null } = {}) =>
  buildTimeline({
    alerts: liveAlerts,
    investigation: 'investigation' in over ? over.investigation! : liveInvestigation,
    actions: 'actions' in over ? over.actions! : [liveAction],
    evidence: [liveChangeEvidence],
  })

/** Everything an entry says, as one string. */
const said = (entry: TimelineEntry) => [entry.headline, ...(entry.details ?? [])].join(' | ')
const entry = (entries: TimelineEntry[], id: RegExp) => entries.find((e) => id.test(e.id))!
const clock = (entries: TimelineEntry[]) => entries.map((e) => `${e.at.slice(11, 19)} ${e.id.split('-').slice(0, 2).join('-')}`)

describe('only what was true then', () => {
  it('shows the 13:09 review as confirmed by a person, with no word of the remediation at 13:51', () => {
    const review = entry(build(), /^review/)
    expect(review.at.slice(11, 19)).toBe('13:09:21')
    expect(review.headline).toBe('Hypothesis 1 (payment) confirmed by SK (dev)')
    expect(said(review)).not.toMatch(/remediation|status/i)
  })

  it('never puts a hypothesis status on a review, whatever the hypothesis is now', () => {
    for (const status of ['proposed', 'evidence_verified', 'human_confirmed', 'confirmed_by_remediation', 'remediation_inconclusive']) {
      const investigation = {
        ...liveInvestigation,
        hypotheses: liveInvestigation.hypotheses.map((h) => ({ ...h, status })),
      } as unknown as Investigation
      expect(said(entry(build({ investigation }), /^review/))).not.toMatch(/remediation|inconclusive|evidence.verified|status/i)
    }
  })

  it('says a review corrected or rejected the hypothesis, with the reviewer\'s note', () => {
    const withReview = (review: object) =>
      ({
        ...liveInvestigation,
        hypotheses: [{ ...liveInvestigation.hypotheses[0], review: { ...liveInvestigation.hypotheses[0].review, ...review } }],
      }) as unknown as Investigation
    const corrected = entry(build({ investigation: withReview({ verdict: 'correct', corrected_service: 'order', corrected_category: 'config_error', note: 'It was the config.' }) }), /^review/)
    expect(corrected.headline).toBe('Hypothesis 1 (payment) corrected by SK (dev)')
    expect(corrected.details).toEqual(['Corrected to order, config error', 'It was the config.'])
    expect(entry(build({ investigation: withReview({ verdict: 'reject', note: null }) }), /^review/).headline).toBe(
      'Hypothesis 1 (payment) rejected by SK (dev)',
    )
  })

  it('says nothing of the investigation\'s status when it starts', () => {
    const started = entry(build(), /^inv-start/)
    expect(started.headline).toBe('Investigation started')
    expect(said(started)).not.toMatch(/done|status/i)
  })

  it('says how the investigation ended, at the time it ended', () => {
    expect(entry(build(), /^inv-end/).headline).toBe('Investigation finished')
    const degraded = { ...liveInvestigation, status: 'degraded', degraded_reason: 'Gemini was unavailable' } as unknown as Investigation
    const end = entry(build({ investigation: degraded }), /^inv-end/)
    expect(end.tone).toBe('warning')
    expect(said(end)).toContain('Gemini was unavailable')
    const failed = { ...liveInvestigation, status: 'failed', error: 'timeout' } as unknown as Investigation
    expect(entry(build({ investigation: failed }), /^inv-end/)).toMatchObject({ headline: 'Investigation failed', tone: 'critical' })
  })

  it('puts the remediation result on the verification entry, and on it alone', () => {
    const entries = build()
    const verified = entry(entries, /^action-verified/)
    expect(verified.at.slice(11, 19)).toBe('13:51:15')
    expect(verified.headline).toBe('Rollback verified on payment')
    expect(said(verified)).toContain('payment, order, gateway healthy for 30 s')
    expect(said(verified)).toMatch(/Confirmed by remediation/)
    const others = entries.filter((e) => e !== verified).map(said).join('\n')
    expect(others).not.toMatch(/confirmed by remediation|verified/i)
  })

  it('does not show the action\'s current status on its earlier entries', () => {
    const entries = build()
    for (const id of [/^action-created/, /^action-approval/, /^action-executed/]) {
      expect(said(entry(entries, id))).not.toMatch(/verified|status/i)
    }
  })

  it('reads a failed check as not verified, with the amber tone', () => {
    const failed = {
      ...liveAction,
      status: 'verification_failed',
      verification: { outcome: 'not_verified', reason: 'order still above 5%', hypothesis_status: 'remediation_inconclusive' },
    } as unknown as ActionRecord
    const verified = entry(build({ actions: [failed] }), /^action-verified/)
    expect(verified.headline).toBe('Rollback not verified on payment')
    expect(verified.tone).toBe('warning')
    expect(said(verified)).toContain('order still above 5%')
  })

  it('leaves out what the API does not give', () => {
    const bare = { ...liveAction, executed_at: null, verified_at: null, latest_approval: null, result: null, verification: null } as unknown as ActionRecord
    const entries = build({ actions: [bare] })
    expect(entries.filter((e) => e.kind === 'action').map((e) => e.headline)).toEqual(['Rollback proposed for payment'])
  })
})

describe('the approval', () => {
  it('sits between "proposed" and "executed", with who and when', () => {
    const entries = build()
    const actionEntries = entries.filter((e) => e.kind === 'action' || e.kind === 'check')
    expect(clock(actionEntries)).toEqual([
      '13:06:14 action-created',
      '13:44:43 action-approval',
      '13:48:39 action-executed',
      '13:51:15 action-verified',
    ])
    const approval = entry(entries, /^action-approval/)
    expect(approval.headline).toBe('Rollback approved by SK (dev)')
    expect(approval.at).toBe('2026-12-13T13:44:43.025744Z')
  })

  it('carries the reason when the API returns one, and no empty line when it does not', () => {
    expect(entry(build(), /^action-approval/).details ?? []).toEqual([])
    const withReason = { ...liveAction, latest_approval: { ...liveAction.latest_approval!, reason: 'Checked the diff.' } } as ActionRecord
    expect(entry(build({ actions: [withReason] }), /^action-approval/).details).toEqual(['Checked the diff.'])
  })

  it('does the same for a block and for a cancel', () => {
    for (const [decision, word] of [['block', 'blocked'], ['cancel', 'cancelled']] as const) {
      const decided = {
        ...liveAction,
        status: word,
        executed_at: null,
        verified_at: null,
        result: null,
        verification: null,
        latest_approval: { ...liveAction.latest_approval!, decision, reason: 'Not now.' },
      } as unknown as ActionRecord
      const entries = build({ actions: [decided] }).filter((e) => e.kind === 'action')
      expect(entries.map((e) => e.headline)).toEqual([
        'Rollback proposed for payment',
        `Rollback ${word} by SK (dev)`,
      ])
      expect(entries[1].details).toEqual(['Not now.'])
    }
  })

  it('names the person by the ID a review of theirs carries, and names no one, never an ID, when it has none', () => {
    const stranger = { ...liveAction, latest_approval: { ...liveAction.latest_approval!, user_id: '0f0f0f0f-aaaa-bbbb-cccc-111122223333' } } as ActionRecord
    expect(entry(build({ actions: [stranger] }), /^action-approval/).headline).toBe(
      // The row's own time says when.
      'Rollback approved',
    )
    expect(SK.id).toBe(liveAction.latest_approval!.user_id)
  })
})

describe('order and content', () => {
  it('runs oldest first and keeps the lifecycle order within one moment', () => {
    const at = new Date(Date.parse('2026-12-13T14:00:00Z')).toISOString()
    const same = { ...liveAction, created_at: at, executed_at: at, verified_at: at, latest_approval: { ...liveAction.latest_approval!, created_at: at } } as ActionRecord
    const actionEntries = build({ actions: [same] }).filter((e) => e.kind === 'action' || e.kind === 'check')
    expect(actionEntries.map((e) => e.id.split('-')[1])).toEqual(['created', 'approval', 'executed', 'verified'])
    const times = build().map((e) => Date.parse(e.at))
    expect(times).toEqual([...times].sort((a, b) => a - b))
  })

  it('shows the change as it happened, with its evidence ID, and the investigation\'s verdict at the investigation', () => {
    const entries = build()
    const change = entry(entries, /^change/)
    expect(change.at.slice(11, 19)).toBe('12:21:51')
    expect(change.headline).toBe('Deployment/payment rollout: image payment-1.4.0 -> payment-1.5.0, revision 26 [E-C-001]')
    expect(said(change)).not.toMatch(/causal/i)
    const end = entry(entries, /^inv-end/)
    expect(end.details?.[0]).toMatch(/^Change on payment judged likely causal: Deployment rollout of payment 1.5.0/)
    expect(end.writtenBy).toBe('gemini-3.6-flash')
  })

  it('falls back to the considered change\'s own words when the evidence is not loaded', () => {
    const entries = buildTimeline({ alerts: [], investigation: liveInvestigation, actions: [], evidence: undefined })
    expect(entry(entries, /^change/).headline).toBe('Rollout on payment [E-C-001]')
  })

  it('does not repeat the alert text in its title, and marks a warning alert and a critical one', () => {
    const [probe, error] = build().filter((e) => e.kind === 'alert')
    expect(probe).toMatchObject({ headline: 'ProbeFailing fired on payment', tone: 'warning' })
    expect(error).toMatchObject({ headline: 'HighErrorRate fired on payment', tone: 'critical' })
    expect(probe.details).toEqual(['3 failed probes within 60 s on pod payment-b85b4687d-xbkm4'])
  })

  it('has no entry with a time it cannot read', () => {
    const bad = [{ ...liveAlerts[0], id: 'x', started_at: 'not a time' }]
    expect(buildTimeline({ alerts: bad, investigation: null, actions: null }).length).toBe(0)
  })
})

describe('gaps', () => {
  it('say how long a quiet stretch was', () => {
    expect(formatGap(41 * 60_000 + 21_000)).toBe('41 min later')
    expect(formatGap(35 * 60_000)).toBe('35 min later')
    expect(formatGap(2 * 3_600_000 + 5 * 60_000)).toBe('2 h 5 min later')
    expect(formatGap(3 * 3_600_000)).toBe('3 h later')
    expect(formatGap(26 * 3_600_000)).toBe('1 d 2 h later')
  })

  it('are not shown for a short wait', () => {
    expect(formatGap(4 * 60_000 + 59_000)).toBeNull()
    expect(formatGap(3_000)).toBeNull()
  })

  it('sit between the entries they separate, in the live timeline', () => {
    const rows = withGaps(build())
    const text = rows.map((row) => (row.type === 'gap' ? `~ ${row.label}` : row.type === 'day' ? `# ${row.date}` : row.entry.at.slice(11, 19)))
    expect(text).toEqual([
      '# 13 Dec 2026',
      '12:21:51',
      '12:21:58',
      '12:22:52',
      '12:23:02',
      '12:23:02',
      '~ 41 min later',
      '13:04:23',
      '13:06:14',
      '13:06:15',
      '13:09:21',
      '~ 35 min later',
      '13:44:43',
      '13:48:39',
      '13:51:15',
    ])
  })

  it('start a new day with its date', () => {
    const next = { ...liveAlerts[0], id: 'later', started_at: '2026-12-14T09:00:00Z' }
    const rows = withGaps(buildTimeline({ alerts: [liveAlerts[0], next], investigation: null, actions: null }))
    expect(rows.map((r) => r.type)).toEqual(['day', 'entry', 'gap', 'day', 'entry'])
  })
})

describe('the day lines are IST days, whatever offset the API wrote', () => {
  const at = (id: string, startedAt: string) => ({ ...liveAlerts[0], id, started_at: startedAt })
  const days = (...alerts: ReturnType<typeof at>[]) =>
    withGaps(buildTimeline({ alerts, investigation: null, actions: null }))
      .filter((row) => row.type === 'day')
      .map((row) => (row.type === 'day' ? row.date : ''))

  it('keeps the instant in UTC and puts an entry with an offset on its IST day', () => {
    const entries = buildTimeline({ alerts: [at('shifted', '2026-12-14T00:30:00+02:00')], investigation: null, actions: null })
    expect(entries[0].at).toBe('2026-12-13T22:30:00.000Z')
    expect(withGaps(entries)[0]).toEqual({ type: 'day', date: '14 Dec 2026' }) // 04:00 IST
  })

  it('starts a new day at midnight IST, though UTC is still on the same day', () => {
    expect(days(at('a', '2026-12-22T18:29:59Z'), at('b', '2026-12-22T18:30:00Z'))).toEqual(['22 Dec 2026', '23 Dec 2026'])
  })

  it('does not start a new day at midnight UTC when IST is on the same day', () => {
    expect(days(at('a', '2026-12-22T23:59:00Z'), at('b', '2026-12-23T00:01:00Z'))).toEqual(['23 Dec 2026'])
  })
})
