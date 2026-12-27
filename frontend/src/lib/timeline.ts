/**
 * The Timeline tab's entries. No endpoint hands the browser a timeline, so they are put together here from
 * three GETs the page already makes: the incident's alerts, the investigation, and the incident's actions.
 *
 * The rule: an entry says only what was true at its own time. The records themselves carry their status
 * *now* (a hypothesis "confirmed by remediation", an action "verified"), so an entry never prints one.
 * Each says what happened, from the field that holds that moment:
 *  - an alert fired (started_at),
 *  - a change happened (the considered change's at),
 *  - the investigation started and finished (started_at, finished_at: how it ended is true at the end),
 *  - a person reviewed a hypothesis (review.at),
 *  - an action was proposed (created_at), decided (latest_approval.created_at), executed (executed_at)
 *    and its check ended (verified_at when it passed; the backend sets that only then, so a check that
 *    ended not verified or unknown is read from verification.finished_at), with the check's own outcome.
 * If the API does not give a moment, there is no entry for it.
 */

import { approverName, peopleById } from '@/lib/people'
import { actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDate, istDayKey } from '@/lib/time'
import { TRUST_LINES } from '@/lib/trustLine'
import type { ActionRecord, Alert, EvidenceItem, Investigation, Service } from '@/types/api'

/** `check` is the end of an action's verification. */
export type TimelineKind = 'alert' | 'change' | 'investigation' | 'review' | 'action' | 'check'

export interface TimelineEntry {
  id: string
  /** ISO time. */
  at: string
  kind: TimelineKind
  /** What happened, in one line. Evidence IDs in it become chips. */
  headline: string
  /** More, only when it says something the headline does not. Evidence IDs become chips here too. */
  details?: string[]
  service?: Service | null
  /** Colour only for a fault: a critical alert or a failure, a warning or a check that did not pass. */
  tone?: 'critical' | 'warning'
  /** The model, for text it wrote. */
  writtenBy?: string
}

export interface TimelineInput {
  alerts: readonly Alert[]
  investigation: Investigation | null
  /** Null when the API has no actions for this incident. */
  actions: readonly ActionRecord[] | null | undefined
  /** The investigation's evidence, to say what a change was. Optional: the entry works without it. */
  evidence?: readonly EvidenceItem[]
}

const isTime = (iso: string | null | undefined): iso is string => Boolean(iso && !Number.isNaN(Date.parse(iso)))

const present = (text: string | null | undefined): text is string => Boolean(text && text.trim())

export function buildTimeline({ alerts, investigation, actions, evidence }: TimelineInput): TimelineEntry[] {
  const entries: TimelineEntry[] = []
  const evidenceById = new Map<string, EvidenceItem>((evidence ?? []).map((item) => [item.id, item]))

  for (const alert of alerts) {
    if (!isTime(alert.started_at)) continue
    entries.push({
      id: `alert-${alert.id}`,
      at: alert.started_at,
      kind: 'alert',
      headline: alert.service ? `${alert.name} fired on ${alert.service}` : `${alert.name} fired`,
      details: present(alert.summary) ? [alert.summary] : undefined,
      service: alert.service,
      tone: alert.severity === 'critical' ? 'critical' : alert.severity === 'warning' ? 'warning' : undefined,
    })
  }

  const people = peopleById([investigation])

  if (investigation) {
    const { started_at: startedAt, finished_at: finishedAt } = investigation

    for (const change of investigation.considered_changes) {
      if (!isTime(change.at)) continue
      const text = change.evidence_id ? evidenceById.get(change.evidence_id)?.summary.text : undefined
      const what = present(text) ? text : `${capitalize(change.kind ?? 'change')} on ${change.service ?? 'a service'}`
      entries.push({
        id: `change-${change.change_event_id ?? change.evidence_id ?? change.at}`,
        at: change.at,
        kind: 'change',
        headline: change.evidence_id ? `${what} [${change.evidence_id}]` : what,
        service: change.service as Service | null | undefined,
      })
    }

    if (isTime(startedAt)) {
      entries.push({
        id: `inv-start-${investigation.id}`,
        at: startedAt,
        kind: 'investigation',
        headline: 'Investigation started',
        details: present(investigation.mode) ? [`Telemetry: ${investigation.mode}`] : undefined,
      })
    }

    if (isTime(finishedAt)) {
      const failed = investigation.status === 'failed'
      const degraded = investigation.status === 'degraded'
      const verdicts = investigation.considered_changes.map(
        (change) =>
          `Change${change.service ? ` on ${change.service}` : ''} judged ${humanize(change.verdict)}: ${change.reason}`,
      )
      const problem = failed ? investigation.error : degraded ? investigation.degraded_reason : null
      const details = [...(present(problem) ? [problem] : []), ...verdicts]
      entries.push({
        id: `inv-end-${investigation.id}`,
        at: finishedAt,
        kind: 'investigation',
        headline: failed ? 'Investigation failed' : degraded ? 'Investigation finished in degraded mode' : 'Investigation finished',
        details: details.length > 0 ? details : undefined,
        tone: failed ? 'critical' : degraded ? 'warning' : undefined,
        writtenBy: verdicts.length > 0 && present(investigation.model) ? investigation.model : undefined,
      })
    }

    for (const hypothesis of investigation.hypotheses) {
      const review = hypothesis.review
      if (!review || !isTime(review.at)) continue
      const verb = { confirm: 'confirmed', correct: 'corrected', reject: 'rejected' }[review.verdict]
      const corrected =
        review.verdict === 'correct' && (review.corrected_service || review.corrected_category)
          ? `Corrected to ${[review.corrected_service, review.corrected_category && humanize(review.corrected_category)].filter(Boolean).join(', ')}`
          : null
      const details = [corrected, review.note].filter(present)
      entries.push({
        id: `review-${hypothesis.id}`,
        at: review.at,
        kind: 'review',
        headline: `Hypothesis ${hypothesis.rank} (${hypothesis.suspected_service}) ${verb} by ${review.user.name}`,
        details: details.length > 0 ? details : undefined,
        service: hypothesis.suspected_service,
      })
    }
  }

  for (const action of actions ?? []) {
    const noun = capitalize(actionNoun(action.action_id))
    const base = { kind: 'action' as const, service: action.target }
    const rank = investigation?.hypotheses.find((h) => h.id === action.hypothesis_id)?.rank

    if (isTime(action.created_at)) {
      entries.push({
        ...base,
        id: `action-created-${action.id}`,
        at: action.created_at,
        headline: `${noun} proposed for ${action.target}`,
        details: [`${capitalize(action.risk)} risk`],
      })
    }

    const approval = action.latest_approval
    if (approval && isTime(approval.created_at)) {
      const by = approverName(people, approval.user_id)
      const verb = { approve: 'approved', block: 'blocked', cancel: 'cancelled' }[approval.decision]
      entries.push({
        ...base,
        id: `action-approval-${action.id}`,
        at: approval.created_at,
        // With no name, no one is named: the row's own time says when.
        headline: by ? `${noun} ${verb} by ${by}` : `${noun} ${verb}`,
        details: present(approval.reason) ? [approval.reason] : undefined,
      })
    }

    if (isTime(action.executed_at)) {
      const outcome = action.result?.outcome
      const refused = present(outcome) && outcome !== 'succeeded' && outcome !== 'replayed'
      const detail = refused
        ? [action.result?.reason ?? humanize(action.result?.code ?? outcome)]
        : action.result?.duration_s != null
          ? [`Took ${Math.round(action.result.duration_s)} s`]
          : []
      entries.push({
        ...base,
        id: `action-executed-${action.id}`,
        at: action.executed_at,
        headline: refused ? `${noun} failed on ${action.target}` : `${noun} executed on ${action.target}`,
        details: detail.length > 0 ? detail : undefined,
        tone: refused ? 'critical' : undefined,
      })
    }

    const verification = action.verification
    const checkEnded = action.verified_at ?? verification?.finished_at
    if (isTime(checkEnded) && verification?.outcome) {
      const passed = verification.outcome === 'verified'
      const status = verification.hypothesis_status
      const standing =
        present(status) && status in TRUST_LINES
          ? `Hypothesis${rank ? ` ${rank}` : ''}: ${TRUST_LINES[status as keyof typeof TRUST_LINES].label.replaceAll('-', ' ')}`
          : null
      const details = [verification.reason, standing].filter(present)
      entries.push({
        ...base,
        kind: 'check',
        id: `action-verified-${action.id}`,
        at: checkEnded,
        headline: passed
          ? `${noun} verified on ${action.target}`
          : verification.outcome === 'not_verified'
            ? `${noun} not verified on ${action.target}`
            : `${noun} check inconclusive on ${action.target}`,
        details: details.length > 0 ? details : undefined,
        tone: passed ? undefined : 'warning',
      })
    }
  }

  // Oldest first. Array.sort is stable, so entries of one moment keep the order they were added in:
  // for an action that is the order of its life. A time with an offset is rewritten in UTC, so every `at`
  // is one kind of string; one already in UTC keeps its full precision. The page shows them in IST.
  return entries
    .map((entry) => (/Z$/i.test(entry.at) ? entry : { ...entry, at: new Date(entry.at).toISOString() }))
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
}

// ---- Layout: days and gaps ----------------------------------------------------------------------

export type TimelineRow =
  | { type: 'day'; date: string } // the IST date, "13 Dec 2026"
  | { type: 'gap'; label: string }
  | { type: 'entry'; entry: TimelineEntry }

/** A wait shorter than this is not worth a line. */
const GAP_FROM_MS = 5 * 60_000

/** "41 min later", or null for a short wait. */
export function formatGap(ms: number): string | null {
  if (ms < GAP_FROM_MS) return null
  const minutes = Math.floor(ms / 60_000)
  const hours = Math.floor(minutes / 60)
  const days = Math.floor(hours / 24)
  const parts =
    days > 0
      ? [[days, 'd'], [hours % 24, 'h']]
      : hours > 0
        ? [[hours, 'h'], [minutes % 60, 'min']]
        : [[minutes, 'min']]
  return `${parts.filter(([n]) => n !== 0).map(([n, unit]) => `${n} ${unit}`).join(' ')} later`
}

/** The entries with a date line where the IST day changes and a gap line where a long wait fell between two. */
export function withGaps(entries: readonly TimelineEntry[]): TimelineRow[] {
  const rows: TimelineRow[] = []
  let previous: TimelineEntry | null = null
  for (const entry of entries) {
    const day = istDayKey(entry.at)
    if (previous) {
      const gap = formatGap(Date.parse(entry.at) - Date.parse(previous.at))
      if (gap) rows.push({ type: 'gap', label: gap })
    }
    if (!previous || istDayKey(previous.at) !== day) rows.push({ type: 'day', date: formatIstDate(entry.at) })
    rows.push({ type: 'entry', entry })
    previous = entry
  }
  return rows
}
