import { actionPhase } from '@/lib/actionState'
import { formatUtcTimestamp } from '@/lib/statusStyles'
import type { ActionRecord } from '@/types/api'

const DECISION_WORDS = { approve: 'Approved', block: 'Blocked', cancel: 'Cancelled' } as const

/** The backend gives a user id, not a name. Long ids are cut so they can be read and compared. */
function whoLabel(userId: string): string {
  return userId.length > 12 ? userId.slice(0, 8) : userId
}

/** Who decided, when and why, from the latest approval row. */
export function DecisionRecord({
  action,
  approvalExpired = false,
}: {
  action: ActionRecord
  /** The card says when an approval ran out; this line then says nothing more. */
  approvalExpired?: boolean
}) {
  const approval = action.latest_approval
  const phase = actionPhase(action)

  if (!approval) {
    if (phase !== 'blocked') return null
    return (
      <section aria-label="Decision" className="flex flex-col gap-1 border-l-2 border-line-strong pl-4 text-sm">
        <p className="font-bold text-foreground">Blocked when it was proposed</p>
        <p className="text-muted-foreground">No person decided this, and the backend did not record why.</p>
      </section>
    )
  }

  return (
    <section aria-label="Decision" className="flex flex-col gap-1 border-l-2 border-line-strong pl-4 text-sm">
      <p className="font-bold text-foreground">
        {DECISION_WORDS[approval.decision]} by user {whoLabel(approval.user_id)}
        <span className="font-normal text-muted-foreground">
          {' '}
          at {formatUtcTimestamp(approval.created_at)}
        </span>
      </p>
      {approval.reason ? (
        <p className="max-w-prose wrap-anywhere text-foreground">Reason: {approval.reason}</p>
      ) : (
        <p className="text-muted-foreground">No reason was recorded.</p>
      )}
      {approval.decision === 'approve' && approval.typed_target ? (
        <p className="text-muted-foreground">Typed target: {approval.typed_target}</p>
      ) : null}
      {phase === 'approved' && !approvalExpired && approval.expires_at ? (
        <p className="text-muted-foreground">
          The approval token expires at {formatUtcTimestamp(approval.expires_at)}.
        </p>
      ) : null}
    </section>
  )
}
