/**
 * What an action is doing, and what a person may still do, read from the backend's record only.
 * There is no business logic here: status, hash and verification come from the API; this module
 * only names them (see docs/executor.md, "Outcomes and status mapping").
 */
import type { ActionRecord, ActionVerification, ConfigMapKeyChange } from '@/types/api'

/**
 * The backend has no `verifying` status: after the executor finishes, the action stays `executed`
 * while `verification.outcome` is null. That state is `verifying` here.
 */
export type ActionPhase =
  | 'proposed'
  | 'dry_run_done'
  | 'approved'
  | 'executing'
  | 'verifying'
  | 'verified'
  | 'not_verified'
  | 'unknown'
  | 'failed'
  | 'blocked'
  | 'cancelled'

/** Green's third place in DESIGN.md: the executor ran the approved action and the post-check passed. */
export function isConfirmedByRemediation(action: ActionRecord): boolean {
  return (
    action.status === 'verified' &&
    action.verification?.outcome === 'verified' &&
    Boolean(action.verified_at) &&
    (action.action_id !== 'revert_configmap' || (
      action.result?.needs_inspection !== true &&
      action.result?.configmap_restored !== false &&
      action.result?.restart_confirmed !== false &&
      (!action.result || action.result.outcome === 'succeeded')
    ))
  )
}

export function actionPhase(action: ActionRecord): ActionPhase {
  switch (action.status) {
    case 'executed':
      // Only the backend ends verification. A countdown reaching zero does not.
      return 'verifying'
    case 'verified':
      // A status the verification record does not back is never read as success.
      return isConfirmedByRemediation(action) ? 'verified' : 'unknown'
    case 'verification_failed':
      return action.verification?.outcome === 'not_verified' ? 'not_verified' : 'unknown'
    default:
      return action.status
  }
}

export const canRequestDryRun = (a: ActionRecord) => a.status === 'proposed'
export const canBlock = (a: ActionRecord) => a.status === 'proposed' || a.status === 'dry_run_done'
/** Until execution starts: `approved` is still cancellable, `executing` is not. */
export const canCancel = (a: ActionRecord) => canBlock(a) || a.status === 'approved'

/** A dry-run the executor refused is stored as `{refused, reason}` and the status stays `proposed`. */
export function dryRunRefusal(action: ActionRecord): { code: string; reason: string } | null {
  const diff = action.dry_run_diff
  if (!diff || typeof diff.refused !== 'string') return null
  return {
    code: diff.refused,
    reason: typeof diff.reason === 'string' && diff.reason ? diff.reason : 'No reason was given.',
  }
}

function keyChange(value: unknown): value is ConfigMapKeyChange {
  return typeof value === 'object' && value !== null &&
    'key' in value && typeof value.key === 'string' && value.key.trim() !== '' &&
    'current_value' in value && typeof value.current_value === 'string' &&
    'restored_value' in value && typeof value.restored_value === 'string' &&
    value.current_value !== value.restored_value
}

/** Validate the whole public preview before showing any values or accepting a decision. */
export function configMapChanges(action: ActionRecord): ConfigMapKeyChange[] | null {
  const d = action.dry_run_diff
  if (
    action.action_id !== 'revert_configmap' || action.status === 'proposed' || !d || typeof d !== 'object' || 'refused' in d ||
    !action.target || typeof action.configmap !== 'string' || !action.configmap.trim() ||
    typeof action.namespace !== 'string' || !action.namespace.trim() ||
    typeof action.action_hash !== 'string' || !action.action_hash.trim() || Object.keys(action.params ?? {}).length ||
    d.action_type !== action.action_id || d.service !== action.target || d.deployment !== action.target ||
    d.configmap !== action.configmap || d.resource !== `ConfigMap/${action.configmap}` ||
    d.namespace !== action.namespace || d.dry_run_server_side !== 'passed' || d.restart_required !== true
  ) return null

  const changes: unknown = d.key_changes
  if (!Array.isArray(changes) || !changes.length || !changes.every(keyChange)) return null
  return new Set(changes.map(c => c.key)).size === changes.length ? changes : null
}

export function configMapHold(action: ActionRecord): string | null {
  if (action.action_id !== 'revert_configmap' || !canCancel(action)) return null
  if (action.result?.needs_inspection || ['indeterminate', 'unknown', 'needs_inspection'].includes(action.result?.outcome ?? '')) {
    return 'Inspect the ConfigMap and Deployment before taking further action.'
  }
  if (action.status === 'proposed') return null
  if (!configMapChanges(action)) return 'The ConfigMap preview is incomplete or inconsistent. Refresh to check the plan.'
  const approval = action.latest_approval
  if (action.status === 'approved' && (
    approval?.decision !== 'approve' || approval.action_id !== action.id ||
    approval.action_hash !== action.action_hash || approval.typed_target !== action.target ||
    !approval.expires_at || Number.isNaN(Date.parse(approval.expires_at))
  )) {
    return 'The approval does not match this ConfigMap preview.'
  }
  return null
}

export function dryRunReturned(action: ActionRecord): boolean {
  return (
    action.status === 'dry_run_done' &&
    !configMapHold(action) &&
    Boolean(action.action_hash) &&
    action.dry_run_diff !== null &&
    dryRunRefusal(action) === null
  )
}

export interface ApprovalCondition {
  id: 'dry-run' | 'target' | 'reason'
  /** What is still to do, worded as an instruction. */
  label: string
  met: boolean
}

/**
 * The gate in front of Approve. `openedHash` is the action hash the dialog opened on, so a dry-run
 * that changes under it (a new hash, another status) closes the gate: the approval is for the exact
 * action the person read.
 */
export function approvalConditions(input: {
  action: ActionRecord
  openedHash: string | null
  typedTarget: string
  reason: string
}): ApprovalCondition[] {
  const { action, openedHash, typedTarget, reason } = input
  return [
    {
      id: 'dry-run',
      label: 'Get a dry-run result for this exact action',
      met: dryRunReturned(action) && openedHash !== null && action.action_hash === openedHash,
    },
    {
      id: 'target',
      label: action.action_id === 'revert_configmap' ? 'Type the service name exactly' : 'Type the target name exactly',
      // Strict equality: case and spaces count.
      met: typedTarget === action.target,
    },
    { id: 'reason', label: 'Write a reason', met: reason.trim().length > 0 },
  ]
}

export const canApprove = (conditions: ApprovalCondition[]) => conditions.every((c) => c.met)

/** The whole time verification has: timeout_s, else deadline_at - started_at. Null when neither is known. */
function verificationWindowS(verification: ActionVerification, deadlineMs: number): number | null {
  if (verification.timeout_s && verification.timeout_s > 0) return Math.floor(verification.timeout_s)
  const started = verification.started_at ? Date.parse(verification.started_at) : NaN
  return Number.isNaN(started) ? null : Math.max(0, Math.floor((deadlineMs - started) / 1000))
}

/**
 * Seconds left until `deadline_at`, rounded up, and never more than the whole window: a browser clock a
 * moment behind the server's would otherwise start it at 5:01 for a 5-minute check. Reaching zero decides
 * nothing.
 */
export function countdown(
  verification: ActionVerification | null | undefined,
  nowMs: number,
): { remainingS: number; expired: boolean } | null {
  const deadline = verification?.deadline_at ? Date.parse(verification.deadline_at) : NaN
  if (!verification || Number.isNaN(deadline)) return null
  const window = verificationWindowS(verification, deadline)
  const left = Math.max(0, Math.ceil((deadline - nowMs) / 1000))
  const remainingS = window === null ? left : Math.min(left, window)
  return { remainingS, expired: remainingS === 0 }
}

/** 299 becomes "4:59". */
export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/**
 * How long everything has held, capped at the stable window: "healthy for N of stable_s s". It counts from
 * healthy_since to the newest sample the backend took, and never past deadline_at, so it moves only when the
 * backend reports and stops when the time to verify is up. The browser clock plays no part.
 */
export function healthyFor(
  verification: ActionVerification | null | undefined,
): { seconds: number; of: number } | null {
  const since = verification?.healthy_since ? Date.parse(verification.healthy_since) : NaN
  const of = verification?.stable_s
  if (Number.isNaN(since) || !of) return null
  const sampled = (verification?.samples ?? []).map((s) => Date.parse(s.at)).filter((ms) => !Number.isNaN(ms))
  if (sampled.length === 0) return null
  const deadline = verification?.deadline_at ? Date.parse(verification.deadline_at) : NaN
  const end = Number.isNaN(deadline) ? Math.max(...sampled) : Math.min(Math.max(...sampled), deadline)
  return { seconds: Math.min(of, Math.max(0, Math.floor((end - since) / 1000))), of }
}

/** The refusals that mean the stored approval token can no longer start the action. */
export const TOKEN_GONE_CODES: readonly string[] = ['approval_token_expired', 'approval_token_invalid']

/**
 * Whether an approved action's approval has run out. The server's refusal (`refusalCode`) decides when there
 * is one; until then the browser clock is compared with the approval's expires_at.
 */
export function approvalExpiry(
  action: ActionRecord,
  nowMs: number,
  refusalCode: string | null,
): { expired: boolean; at: string | null; by: 'server' | 'clock' | null } {
  const at = action.latest_approval?.decision === 'approve' ? (action.latest_approval.expires_at ?? null) : null
  if (action.status !== 'approved') return { expired: false, at, by: null }
  if (refusalCode !== null && TOKEN_GONE_CODES.includes(refusalCode)) return { expired: true, at, by: 'server' }
  const ms = at ? Date.parse(at) : NaN
  if (!Number.isNaN(ms) && nowMs >= ms) return { expired: true, at, by: 'clock' }
  return { expired: false, at, by: null }
}

/** How long after execution a missing verification record counts as overdue. */
export const VERIFY_SILENCE_MS = 60_000

/** executed_at, when the action has been verifying that long with no verification record at all; else null. */
export function verificationSilentSince(action: ActionRecord, nowMs: number): string | null {
  if (actionPhase(action) !== 'verifying' || action.verification) return null
  const executed = action.executed_at ? Date.parse(action.executed_at) : NaN
  if (Number.isNaN(executed) || nowMs - executed < VERIFY_SILENCE_MS) return null
  return action.executed_at ?? null
}

/** The newest sample of each service, in the order the services first appear. */
export function latestSamples(verification: ActionVerification | null | undefined) {
  const byService = new Map<string, NonNullable<ActionVerification['samples']>[number]>()
  for (const sample of verification?.samples ?? []) byService.set(sample.service, sample)
  return [...byService.values()]
}

/** Actions the page should keep fresh by polling, in case the event stream drops. */
export function isInFlight(action: ActionRecord): boolean {
  const phase = actionPhase(action)
  return phase === 'executing' || phase === 'verifying'
}
