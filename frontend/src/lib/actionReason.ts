/**
 * An action whose reason is gone. The server alone decides that (backend/app/actions/reason.py) and says it with every
 * action it sends: `still_allowed` and `not_allowed_reason`. If it changes after the page read it, the server answers 409
 * with the sentence and blocks the action, or its worker fails it; the same sentence is then in `result.reason`.
 */
import { canCancel } from '@/lib/actionState'
import { ApiError } from '@/lib/apiError'
import type { ActionRecord } from '@/types/api'

export const REASON_GONE_CODE = 'action_reason_gone'

/** The server's sentence, when it refused a request because the action's reason is gone; else null. */
export function reasonGoneSentence(err: unknown): string | null {
  return err instanceof ApiError && err.code === REASON_GONE_CODE ? err.message : null
}

/**
 * Why the server would take an open action no further, or null while it would. Null too when the server does not say (an
 * older backend): it decides on the request then. An action that is over says how it ended instead.
 */
export function notAllowedReason(action: ActionRecord): string | null {
  if (action.still_allowed !== false || !canCancel(action)) return null
  return action.not_allowed_reason || 'The server no longer allows this action.'
}

/** Why the server blocked the action. Null when a person blocked it, or on an old record without a reason. */
export function serverBlockReason(action: ActionRecord): string | null {
  if (action.status !== 'blocked' || action.latest_approval?.decision === 'block') return null
  return action.result?.reason || null
}

/** After a blocked action: nothing brings it back, and where a new one comes from. */
export function finalLine(runInProgress: boolean): string {
  return `This is final. A new investigation has to suggest a new action. ${
    runInProgress ? 'One is running now.' : 'To start one, choose Re-run investigation at the top of the page.'
  }`
}
