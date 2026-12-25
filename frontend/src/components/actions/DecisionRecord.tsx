import type { Ref } from 'react'

import { Part } from '@/components/incident/Part'
import { serverBlockReason } from '@/lib/actionReason'
import { actionPhase } from '@/lib/actionState'
import { approverName, type PeopleById } from '@/lib/people'
import { formatIstDateTime } from '@/lib/time'
import type { ActionRecord } from '@/types/api'

const DECISION_WORDS = { approve: 'Approved', block: 'Blocked', cancel: 'Cancelled' } as const

const NO_ONE: PeopleById = new Map()

/** Who decided, when and why, from the latest approval row. */
export function DecisionRecord({
  action,
  approvalExpired = false,
  people = NO_ONE,
  textRef,
}: {
  action: ActionRecord
  /** The card says when an approval ran out; this line then says nothing more. */
  approvalExpired?: boolean
  /** Names by user id (the approval row has only the id). Without the person in it, the line says when only. */
  people?: PeopleById
  /** The line that says who decided, for focus to go to. */
  textRef?: Ref<HTMLParagraphElement>
}) {
  const approval = action.latest_approval
  const phase = actionPhase(action)
  const who = approval ? approverName(people, approval.user_id) : null

  // Why is said above, at the step it stands at.
  const byServer = serverBlockReason(action) !== null ? 'Blocked by the server' : null

  if (!approval) {
    if (phase !== 'blocked') return null
    if (byServer) {
      return (
        <Part title="Decision">
          <p ref={textRef} tabIndex={-1} className="text-[17px] font-bold text-ink">{byServer}</p>
        </Part>
      )
    }
    return (
      <Part title="Decision">
<div className="flex flex-col gap-1 text-base">
        <p ref={textRef} tabIndex={-1} className="text-[17px] font-bold text-ink">Blocked when it was proposed</p>
        <p className="text-ink-muted">No person decided this, and the backend did not record why.</p>
      </div>
</Part>
    )
  }

  return (
    <Part title="Decision">
<div className="flex flex-col gap-1 text-base">
      {byServer ? <p className="text-[17px] font-bold text-ink">{byServer}</p> : null}
      <p ref={textRef} tabIndex={-1} className="text-[17px] font-bold text-ink">
        {DECISION_WORDS[approval.decision]}
        {who ? ` by ${who}` : null}
        <span className="font-normal text-ink-muted">
          {' '}
          at {formatIstDateTime(approval.created_at)}
        </span>
      </p>
      {approval.reason ? (
        <p className="max-w-prose wrap-anywhere text-ink">{byServer ? 'Reason for approving' : 'Reason'}: {approval.reason}</p>
      ) : (
        <p className="text-ink-muted">No reason was recorded.</p>
      )}
      {approval.decision === 'approve' && approval.typed_target ? (
        <p className="text-ink-muted">Typed target: {approval.typed_target}</p>
      ) : null}
      {phase === 'approved' && !approvalExpired && approval.expires_at ? (
        <p className="text-ink-muted">
          The approval token expires at {formatIstDateTime(approval.expires_at)}.
        </p>
      ) : null}
    </div>
</Part>
  )
}
