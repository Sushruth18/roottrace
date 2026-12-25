import { CheckIcon } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { actionPhase, approvalExpiry } from '@/lib/actionState'
import { PHASE_LABELS, PHASE_STYLES } from '@/lib/statusStyles'
import { useNow } from '@/lib/useNow'
import type { ActionRecord } from '@/types/api'

/**
 * The action's state as a tag. The label is the state's name, so colour is never the only signal;
 * only a backend-confirmed remediation gets the green border and the check. An approval that ran out is not
 * "Approved" any more: the clock says so, or the server did (`approvalExpired`).
 */
export function ActionStatusBadge({ action, approvalExpired = false }: { action: ActionRecord; approvalExpired?: boolean }) {
  const phase = actionPhase(action)
  const now = useNow(phase === 'approved')
  if (phase === 'approved' && (approvalExpired || approvalExpiry(action, now, null).expired)) {
    return (
      <Badge variant="outline" className={PHASE_STYLES.unknown}>
        Approval expired
      </Badge>
    )
  }
  return (
    <Badge variant="outline" className={PHASE_STYLES[phase]}>
      {phase === 'verified' ? <CheckIcon aria-hidden="true" className="text-healthy" /> : null}
      {PHASE_LABELS[phase]}
    </Badge>
  )
}
