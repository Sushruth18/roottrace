import { StateNote } from '@/components/layout/Section'
import { useIncident, useInvestigation } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import type { HypothesisStatus, InvestigationStatus } from '@/types/api'

const RUNNING: readonly InvestigationStatus[] = ['queued', 'collecting', 'scoring', 'gemini', 'verifying']
const NOT_CONFIRMED: readonly HypothesisStatus[] = [
  'proposed',
  'unsupported',
  'human_rejected',
  'remediation_inconclusive',
]

/**
 * Says why there is nothing to approve. The backend has no field for it, so this reads what it does
 * give: the latest investigation and its top hypothesis.
 */
export function NoActionNote({ incidentId }: { incidentId: string }) {
  const incident = useIncident(incidentId)
  const latest = incident.data?.latest_investigation ?? null
  const investigation = useInvestigation(latest?.id ?? '')
  const top = investigation.data?.hypotheses.find((h) => h.rank === 1)

  let why: string
  if (incident.isLoading || (latest && investigation.isLoading)) {
    why = ''
  } else if (!latest) {
    why = 'No investigation has run for this incident yet, so there is no root cause to act on.'
  } else if (RUNNING.includes(latest.status)) {
    why = `The investigation is still running (${humanize(latest.status)}). An action can be proposed once it finishes.`
  } else if (latest.status === 'failed') {
    why = 'The investigation failed, so no action was proposed.'
  } else if (top && NOT_CONFIRMED.includes(top.status)) {
    why = `The root cause is not confirmed: the top hypothesis is ${humanize(top.status)}, and an action is only proposed for one the evidence supports.`
  } else {
    why = 'The investigation finished without proposing an action, and the backend does not record why.'
  }

  return (
    <StateNote className="max-w-prose py-0 text-[18px] text-ink">
      No remediation action has been proposed for this incident yet. {why}
    </StateNote>
  )
}
