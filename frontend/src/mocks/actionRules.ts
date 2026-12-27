/**
 * The mock server's rules for whether an action may still be approved or run, as the backend has them:
 * find_reason_gone (backend/app/actions/reason.py), newer_runs and replaced_by (backend/app/reviews/newer_runs.py),
 * the hypothesis part of evaluate_policy (actions/policy.py) and _why_not_allowed (actions/service.py).
 * Only the mock server uses them. The page shows what the server says and has no such rule of its own.
 */
import type { ActionRecord, ActionStatus, HypothesisStatus, HypothesisView, Investigation } from '@/types/api'

export const REASON_GONE_CODE = 'action_reason_gone'
export const VERSION_REMOVED_RULE = 'version_already_removed'

/** The backend's sentences. */
export const REASONS = {
  rejected: 'The cause was rejected, so this action can no longer run.',
  unsupported: 'The evidence does not support the cause, so this action can no longer run.',
  corrected: 'The cause was corrected to something else, so this action can no longer run.',
  notFinished: 'The investigation did not finish, so this action cannot run.',
  newerTurnedDown: 'A person rejected or corrected the answer of a newer investigation, so this action can no longer run.',
  newerNoFault: 'A newer investigation found no clear fault, so this action can no longer run.',
  newerDiffers: 'A newer investigation found a different cause, so this action can no longer run.',
  otherConfirmed: 'A person confirmed another cause, so this action can no longer run.',
  resolved: 'The incident is resolved, so this action can no longer run.',
} as const

export const versionRemoved = (target: string) =>
  `An earlier rollback already removed the version of ${target} that this action would bring back, so it cannot run.`

const NEWER_WITHOUT_ANSWER = 'A newer investigation ended without a supported answer.'

const OVER: Partial<Record<ActionStatus, string>> = {
  blocked: 'This action was blocked.',
  cancelled: 'This action was cancelled.',
  executing: 'This action is already running.',
  executed: 'This action has already run.',
  verified: 'This action has already run.',
  verification_failed: 'This action has already run.',
  failed: 'This action failed and cannot be started again.',
}

/** What the server reads to decide: the incident's runs as they stand now, and every action, of any incident. */
export interface MockWorld {
  investigations: readonly Investigation[]
  actions: readonly ActionRecord[]
  incidentResolved: boolean
}

const time = (iso: string | null | undefined) => (iso ? Date.parse(iso) : -Infinity)
const rank1 = (inv: Investigation) => inv.hypotheses.find((h) => h.rank === 1)
const sameCause = (a: HypothesisView, b: HypothesisView) =>
  a.suspected_service === b.suspected_service && a.fault_category === b.fault_category

/** The runs that ended after this one, newest first. */
function newerRuns(investigationId: string, investigations: readonly Investigation[]): Investigation[] {
  const ended = investigations
    .filter((inv) => ['done', 'degraded', 'failed'].includes(inv.status))
    .sort(
      (a, b) =>
        time(b.finished_at) - time(a.finished_at) ||
        time(b.created_at) - time(a.created_at) ||
        b.id.localeCompare(a.id),
    )
  const own = ended.findIndex((inv) => inv.id === investigationId)
  return own === -1 ? ended : ended.slice(0, own)
}

const SUPPORTED: readonly HypothesisStatus[] = [
  'evidence_verified',
  'human_confirmed',
  'confirmed_by_remediation',
  'remediation_inconclusive',
]

/** The run's answer, when the evidence supported it and it names a cause (or finds no clear fault). */
function supportedAnswer(inv: Investigation): HypothesisView | undefined {
  const top = rank1(inv)
  return inv.status === 'done' && top && SUPPORTED.includes(top.status) && top.fault_category !== 'unknown' ? top : undefined
}

const turnedDown = (inv: Investigation) => ['human_rejected', 'human_corrected'].includes(rank1(inv)?.status ?? '')

function replacedBy(newer: readonly Investigation[], cause: HypothesisView): string | null {
  if (newer.some(turnedDown)) return REASONS.newerTurnedDown
  const answer = newer.map(supportedAnswer).find((h) => h !== undefined)
  if (!answer || sameCause(answer, cause)) return null
  return answer.fault_category === 'no_clear_fault' ? REASONS.newerNoFault : REASONS.newerDiffers
}

function causeGone(action: ActionRecord, cause: HypothesisView): string | null {
  if (cause.status === 'human_rejected') return REASONS.rejected
  if (cause.status === 'unsupported') return REASONS.unsupported
  if (cause.status !== 'human_corrected') return null
  // Corrected, and still this service: so the category changed, and the action was for another kind of fault.
  return cause.corrected_service !== action.target || cause.suspected_service === action.target ? REASONS.corrected : null
}

/** Since it was proposed: another cause was confirmed, or this same one was turned down where another run gave it. */
function turnedDownSince(action: ActionRecord, cause: HypothesisView, investigations: readonly Investigation[]): string | null {
  const reviewed = investigations
    .flatMap((inv) => inv.hypotheses)
    .filter((h) => h.id !== cause.id && h.review && time(h.review.at) > time(action.created_at))
    .sort((a, b) => time(b.review?.at) - time(a.review?.at))
  for (const h of reviewed) {
    const verdict = h.review?.verdict
    if (verdict === 'confirm' && !sameCause(h, cause)) return REASONS.otherConfirmed
    if (verdict !== 'confirm' && sameCause(h, cause)) return verdict === 'reject' ? REASONS.rejected : REASONS.corrected
  }
  return null
}

interface ExpectedState {
  from_images?: Record<string, string>
  to_images?: Record<string, string>
  from_revision?: number
  to_revision?: number
}
const expectedOf = (diff: ActionRecord['dry_run_diff']) => diff?.expected as ExpectedState | undefined
const sameImages = (a?: Record<string, string>, b?: Record<string, string>) => JSON.stringify(a) === JSON.stringify(b)

/** Would this rollback bring back a version that an earlier one took off the service? */
export function versionAlreadyRemoved(
  action: ActionRecord,
  diff: ActionRecord['dry_run_diff'],
  actions: readonly ActionRecord[],
): string | null {
  const next = expectedOf(diff)
  if (!next?.to_images) return null
  const removed = actions.some((other) => {
    if (other.id === action.id || other.target !== action.target || other.action_id !== 'rollback_deployment') return false
    const earlier = expectedOf(other.dry_run_diff)
    if (!other.executed_at || !earlier || !sameImages(earlier.from_images, next.to_images)) return false
    return !sameImages(earlier.to_images, next.to_images) || earlier.from_revision === next.to_revision
  })
  return removed ? versionRemoved(action.target) : null
}

const causeOf = (action: ActionRecord, investigations: readonly Investigation[]) =>
  investigations.flatMap((inv) => inv.hypotheses).find((h) => h.id === action.hypothesis_id)

/** find_reason_gone: the sentence, or null while the action's reason stands. */
export function reasonGone(action: ActionRecord, { investigations, actions, incidentResolved }: MockWorld): string | null {
  const cause = causeOf(action, investigations)
  const gone = cause ? causeGone(action, cause) : null
  if (gone) return gone
  const own = investigations.find((inv) => inv.id === action.investigation_id)
  if (own && own.status !== 'done' && own.status !== 'degraded') return REASONS.notFinished
  if (cause && own) {
    const since = replacedBy(newerRuns(own.id, investigations), cause) ?? turnedDownSince(action, cause, investigations)
    if (since) return since
  }
  if (incidentResolved) return REASONS.resolved
  return versionAlreadyRemoved(action, action.dry_run_diff, actions)
}

/** DENIED_HYPOTHESIS_STATUSES in policy.py. */
const DENIED: readonly HypothesisStatus[] = [
  'proposed',
  'unsupported',
  'human_rejected',
  'remediation_inconclusive',
  'confirmed_by_remediation',
]

/** evaluate_policy, the hypothesis part: why a dry-run or an approval is refused (409 policy_denied), or null. */
export function policyRefusal(action: ActionRecord, investigations: readonly Investigation[]): string | null {
  const cause = causeOf(action, investigations)
  if (!cause) return null
  if (DENIED.includes(cause.status)) return `cannot approve action for hypothesis with status '${cause.status}'`
  const service = cause.status === 'human_corrected' ? cause.corrected_service : cause.suspected_service
  if (!service) return 'human_corrected hypothesis has no Review.corrected_service'
  return action.target === service ? null : `target '${action.target}' does not match hypothesis service '${service}'`
}

function whyNotAllowed(action: ActionRecord, world: MockWorld): string | null {
  const over = OVER[action.status]
  if (over) return (action.result?.code === REASON_GONE_CODE && action.result.reason) || over
  const gone = reasonGone(action, world)
  if (gone) return gone
  if (action.dry_run_diff?.refused === VERSION_REMOVED_RULE) return String(action.dry_run_diff.reason)
  const policy = policyRefusal(action, world.investigations)
  if (policy) return `The action policy refuses it: ${policy}.`
  if (action.status === 'approved' && time(action.latest_approval?.expires_at) <= Date.now()) {
    return 'The approval is no longer valid, so this action cannot run.'
  }
  return null
}

function newerRunNote(action: ActionRecord, { investigations }: MockWorld): string | null {
  if (OVER[action.status] || !action.investigation_id) return null
  const newest = newerRuns(action.investigation_id, investigations).at(0)
  return !newest || supportedAnswer(newest) || turnedDown(newest) ? null : NEWER_WITHOUT_ANSWER
}

/** The three read-only fields every action in a response has, worked out on each read. */
export function serverFields(action: ActionRecord, world: MockWorld) {
  const not_allowed_reason = whyNotAllowed(action, world)
  return { still_allowed: not_allowed_reason === null, not_allowed_reason, newer_run_note: newerRunNote(action, world) }
}
