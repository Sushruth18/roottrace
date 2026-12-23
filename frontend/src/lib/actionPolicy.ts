/**
 * The hypothesis part of the backend's action policy (backend/app/actions/policy.py, evaluate_policy): the
 * server refuses a dry-run or an approval for an action whose hypothesis is in one of these states, with
 * 409 policy_denied. The action's own status does not change, so the page reads the hypothesis to know.
 */
import type { HypothesisStatus, Service } from '@/types/api'

/** DENIED_HYPOTHESIS_STATUSES in policy.py. */
const DENIED: readonly HypothesisStatus[] = [
  'proposed',
  'unsupported',
  'human_rejected',
  'remediation_inconclusive',
  'confirmed_by_remediation',
]

export interface PolicyHypothesis {
  rank: number
  status: HypothesisStatus
  suspected_service: Service
  corrected_service?: Service | null
}

/** Why the server would refuse it, as policy.py words it, or null when the hypothesis allows it. */
export function hypothesisPolicyRefusal(hypothesis: PolicyHypothesis, target: string): string | null {
  if (DENIED.includes(hypothesis.status)) {
    return `cannot approve action for hypothesis with status '${hypothesis.status}'`
  }
  const service = hypothesis.status === 'human_corrected' ? hypothesis.corrected_service : hypothesis.suspected_service
  if (!service) return 'human_corrected hypothesis has no Review.corrected_service'
  return target === service ? null : `target '${target}' does not match hypothesis service '${service}'`
}

/**
 * One line for the action card: why it offers neither dry-run nor approval. Only for the states a person
 * causes; the others (not yet verified, already settled by a remediation) are not said here.
 */
export function hypothesisHoldLine(hypothesis: PolicyHypothesis, target: string): string | null {
  if (hypothesisPolicyRefusal(hypothesis, target) === null) return null
  const which = `hypothesis ${hypothesis.rank}`
  switch (hypothesis.status) {
    case 'human_rejected':
      return `A person rejected ${which}, so the server will not dry-run or approve this action.`
    case 'human_corrected':
      return `A person corrected ${which} to another service than ${target}, so the server will not dry-run or approve this action.`
    case 'unsupported':
      return `The evidence does not support ${which}, so the server will not dry-run or approve this action.`
    default:
      return `The server will not dry-run or approve this action while ${which} is ${hypothesis.status.replaceAll('_', ' ')}.`
  }
}
