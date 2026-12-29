import { answerOf } from '@/lib/trustLine'
import type { Alert, EvidenceItem, IncidentSummary, Investigation } from '@/types/api'
import type { CodeFixResponse, CodeResponse } from '@/types/codefix'

export interface CorrectionContext {
  id: string
  incident?: IncidentSummary
  alerts?: Alert[]
  investigation?: Investigation | null
  evidence?: EvidenceItem[]
  code?: CodeResponse
  fix?: CodeFixResponse | null
  localApproval?: boolean
}

interface Stage {
  label: string
  state: 'done' | 'current' | 'failed' | 'waiting'
  outcome: string
  detail?: string
  at?: string | null
}

function waiting(label: string, detail?: string): Stage {
  return { label, state: 'waiting', outcome: 'Waiting', detail }
}

function failure({ id, incident, alerts, code, evidence }: CorrectionContext): Stage {
  const times = [
    incident?.first_alert_at,
    ...(alerts ?? []).filter((a) => incident && a.incident_id === incident.id).map((a) => a.started_at),
  ]
    .filter((time): time is string => !!time && Number.isFinite(Date.parse(time)))
    .sort((a, b) => Date.parse(a) - Date.parse(b))
  if (times.length) return { label: 'Failed', state: 'done', outcome: 'Alert observed', at: times[0] }
  const log = evidence?.find(
    (item) =>
      item.investigation_id === id &&
      item.id === code?.location?.evidence_id &&
      item.type === 'log_cluster' &&
      item.service === code.service,
  )
  // A log cluster can establish failure without establishing its onset.
  if (log && code?.location?.error) return { label: 'Failed', state: 'done', outcome: 'Error observed' }
  return waiting('Failed')
}

function cause({ id, incident, investigation: run, code }: CorrectionContext): Stage {
  const missing = waiting('Cause found')
  if (
    !run ||
    run.id !== id ||
    run.incident_id !== incident?.id ||
    run.status !== 'done' ||
    code?.status === 'unavailable' ||
    !code?.location?.line_confirmed
  )
    return missing
  const lead = run.hypotheses.find((h) => h.rank === 1)
  if (!lead) return missing
  const { service, category } = answerOf(lead)
  if (service !== code.service || category === 'unknown' || category === 'no_clear_fault') return missing
  switch (lead.status) {
    case 'evidence_verified':
      return {
        label: 'Cause found',
        state: 'done',
        outcome: 'Evidence verified',
        at: run.finished_at,
        detail: run.finished_at ? 'Run ended' : undefined,
      }
    case 'human_confirmed':
    case 'human_corrected':
      return {
        label: 'Cause found',
        state: 'done',
        outcome: lead.status === 'human_corrected' ? 'Human correction' : 'Human confirmation',
        at: lead.review?.at,
      }
    case 'confirmed_by_remediation':
      return { label: 'Cause found', state: 'done', outcome: 'Remediation confirmed' }
    default:
      return missing
  }
}

function tested(fix: CorrectionContext['fix']): Stage {
  if (!fix) return waiting('Tested')
  const count = Object.values(fix.runs).filter(Boolean).length
  const detail = count < 3 ? `${3 - count} of 3 results missing` : undefined
  switch (fix.status) {
    case 'testing':
      return { label: 'Tested', state: 'current', outcome: 'Tests running', detail }
    case 'not_proven':
      return { label: 'Tested', state: 'failed', outcome: 'Unsuccessful', detail }
    case 'proven':
      return { label: 'Tested', state: 'done', outcome: 'Tests passed', detail }
    default:
      return waiting('Tested', count ? (detail ?? 'Awaiting verdict') : undefined)
  }
}

function deployment(): Stage {
  // Neither a merged PR nor a considered change identifies a successful rollout of this correction.
  return waiting('Fix released', 'Waiting for confirmation that the corrected code has been deployed.')
}

export function codeFixSteps(context: CorrectionContext): Stage[] {
  const { code, fix, localApproval } = context
  const commit = code?.change?.new_commit.trim()
  const released: Stage =
    commit &&
    code?.service &&
    (!context.investigation ||
      (context.investigation.id === context.id &&
        (!context.incident || context.investigation.incident_id === context.incident.id)))
      ? { label: 'Released', state: 'done', outcome: 'Commit', detail: commit }
      : waiting('Released')
  const stored = fix?.status !== 'refused' && fix?.draft_hash?.trim() && fix.path.trim() && fix.before && fix.after
  let draft = waiting('Fix drafted')
  if (fix?.status === 'refused') draft = { label: 'Fix drafted', state: 'failed', outcome: 'Generation refused' }
  else if (stored) draft = { label: 'Fix drafted', state: 'done', outcome: 'Draft saved' }
  let approval = waiting('Approved')
  if (fix?.status === 'rejected') approval = { label: 'Approved', state: 'failed', outcome: 'Draft rejected' }
  else if (stored && fix?.approved_by?.trim())
    approval = { label: 'Approved', state: 'done', outcome: 'Authorized', detail: fix.approved_by }
  else if (stored && localApproval) approval = { label: 'Approved', state: 'done', outcome: 'Approved locally' }
  return [released, failure(context), cause(context), draft, approval, tested(fix), deployment()]
}
