/**
 * The backend draws the map's origin from the model's rank-1 service. Once a person has corrected
 * the answer to another service, the map follows the person (DESIGN.md: a correction is their answer).
 */
import type { HypothesisView, IncidentTopology } from '@/types/api'

export type OriginLabel = 'Likely origin' | 'Corrected origin'

export function correctOrigin(
  topology: IncidentTopology,
  answer: Pick<HypothesisView, 'status' | 'suspected_service' | 'corrected_service'> | undefined,
): { topology: IncidentTopology; originLabel: OriginLabel } {
  const service = answer?.corrected_service
  if (answer?.status !== 'human_corrected' || !service || service === answer.suspected_service) {
    return { topology, originLabel: 'Likely origin' }
  }

  const listed = topology.nodes.some((n) => n.service === service)
  const nodes = topology.nodes.map((node) => {
    if (node.service === service) return { ...node, role: 'origin' as const }
    // The model's original stays drawn as alerting, with its own anomaly, but is no longer the origin.
    return node.role === 'origin' ? { ...node, role: 'symptom' as const } : node
  })
  if (!listed) nodes.push({ service, anomaly: 'none', role: 'origin' })

  return { topology: { ...topology, nodes }, originLabel: 'Corrected origin' }
}
