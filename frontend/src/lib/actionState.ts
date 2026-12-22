/**
 * What an action is doing, and what a person may still do, read from the backend's record only.
 * There is no business logic here: status, hash and verification come from the API; this module
 * only names them (see docs/executor.md, "Outcomes and status mapping").
 */
import type { ActionRecord, ActionVerification } from '@/types/api'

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
    Boolean(action.verified_at)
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

export function dryRunReturned(action: ActionRecord): boolean {
  return (
    action.status === 'dry_run_done' &&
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
      label: 'Type the target name exactly',
      // Strict equality: case and spaces count.
      met: typedTarget === action.target,
    },
    { id: 'reason', label: 'Write a reason', met: reason.trim().length > 0 },
  ]
}

export const canApprove = (conditions: ApprovalCondition[]) => conditions.every((c) => c.met)

/** Seconds left until `deadline_at`, rounded up. Reaching zero decides nothing. */
export function countdown(
  verification: ActionVerification | null | undefined,
  nowMs: number,
): { remainingS: number; expired: boolean } | null {
  const deadline = verification?.deadline_at ? Date.parse(verification.deadline_at) : NaN
  if (Number.isNaN(deadline)) return null
  const remainingS = Math.max(0, Math.ceil((deadline - nowMs) / 1000))
  return { remainingS, expired: remainingS === 0 }
}

/** 299 becomes "4:59". */
export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** How long everything has held, capped at the stable window: "healthy for N of stable_s s". */
export function healthyFor(
  verification: ActionVerification | null | undefined,
  nowMs: number,
): { seconds: number; of: number } | null {
  const since = verification?.healthy_since ? Date.parse(verification.healthy_since) : NaN
  const of = verification?.stable_s
  if (Number.isNaN(since) || !of) return null
  return { seconds: Math.min(of, Math.max(0, Math.floor((nowMs - since) / 1000))), of }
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
