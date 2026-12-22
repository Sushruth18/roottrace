import { CheckIcon } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { actionPhase } from '@/lib/actionState'
import { PHASE_LABELS, PHASE_STYLES } from '@/lib/statusStyles'
import type { ActionRecord } from '@/types/api'

/**
 * The action's state as a tag. The label is the state's name, so colour is never the only signal;
 * only a backend-confirmed remediation gets the green border and the check.
 */
export function ActionStatusBadge({ action }: { action: ActionRecord }) {
  const phase = actionPhase(action)
  return (
    <Badge variant="outline" className={PHASE_STYLES[phase]}>
      {phase === 'verified' ? <CheckIcon aria-hidden="true" className="text-healthy" /> : null}
      {PHASE_LABELS[phase]}
    </Badge>
  )
}
