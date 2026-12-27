/**
 * The ground picture's facts (DESIGN.md, The ground picture): which services are layers, in what order, and what is
 * said about each. Everything comes from the incident, its answer and the service map's edges.
 */
import { isConfirmedByRemediation } from '@/lib/actionState'
import type { OriginLabel } from '@/lib/correctedOrigin'
import { callDepth, type MapCall } from '@/lib/mapLayout'
import { answerOf } from '@/lib/trustLine'
import { listNames } from '@/lib/words'
import type { ActionRecord, Alert, HypothesisView, Service } from '@/types/api'

export const MOST_LAYERS = 4

export interface GroundLayer {
  service: Service
  origin: boolean
  /** "Alerting", "Alerts ended", "Likely origin", "Likely origin, no alert", … */
  label: string
}

export interface Ground {
  /** Top to bottom: from the shop front down, the origin last. */
  layers: GroundLayer[]
  /** Alerting services there was no layer left for. They sit above the origin. */
  more: Service[]
  origin: Service | null
  /** The service map gave the order. */
  ordered: boolean
}

type Answer = Pick<
  HypothesisView,
  'status' | 'suspected_service' | 'fault_category' | 'corrected_service' | 'corrected_category'
>

/** Where the answer says it started. Null when a person rejected it or the evidence does not support it. */
export function originOf(answer: Answer | undefined): { service: Service; label: OriginLabel } | null {
  if (!answer || answer.status === 'human_rejected' || answer.status === 'unsupported') return null
  const { service, struckService } = answerOf(answer)
  return { service, label: struckService ? 'Corrected origin' : 'Likely origin' }
}

export function groundOf({
  services,
  alerts,
  answer,
  edges,
}: {
  /** The incident's services: each has at least one alert in it. */
  services: readonly Service[]
  /** The incident's alerts, once known: a service whose alerts have all ended is not called alerting. */
  alerts?: readonly Alert[]
  answer?: Answer
  /** The service map's calls; without them the incident's own order stays. */
  edges?: readonly MapCall[]
}): Ground {
  const origin = originOf(answer)
  const depth = callDepth(edges ?? [])
  // A service that is not on the map goes below the ones that are. Equal depth keeps the incident's order.
  const above = [...new Set(services)]
    .filter((service) => service !== origin?.service)
    .sort((a, b) => (depth.get(a) ?? depth.size) - (depth.get(b) ?? depth.size))
  const room = MOST_LAYERS - (origin ? 1 : 0)
  const fires = (service: Service) =>
    !alerts || alerts.some((alert) => alert.service === service && alert.status === 'firing')

  const layers: GroundLayer[] = above
    .slice(0, room)
    .map((service) => ({ service, origin: false, label: fires(service) ? 'Alerting' : 'Alerts ended' }))
  if (origin) {
    const label = services.includes(origin.service) ? origin.label : `${origin.label}, no alert`
    layers.push({ service: origin.service, origin: true, label })
  }
  return { layers, more: above.slice(room), origin: origin?.service ?? null, ordered: depth.size > 0 }
}

/** The picture in words, for a reader who cannot see it. */
export function groundText(ground: Ground, healed: boolean): string {
  const names = (list: readonly GroundLayer[]) => list.map((layer) => `${layer.service}, ${layer.label.toLowerCase()}`)
  const above = ground.layers.filter((layer) => !layer.origin)
  const bottom = ground.layers.find((layer) => layer.origin)
  const more = ground.more.length > 0 ? [`and ${ground.more.length} more, ${listNames(ground.more)}`] : []
  const parts = [...names(above), ...more, ...(bottom ? names([bottom]) : [])].join('; ')
  const crack = !ground.origin
    ? 'No likely origin.'
    : healed
      ? `The crack down to ${ground.origin} is closed.`
      : `One crack runs down to ${ground.origin}.`
  return `${ground.ordered ? 'From the shop front down: ' : ''}${parts}. ${crack}`
}

/**
 * An approved action on the origin ran and its checks passed. An alert that has started since opens the crack again.
 */
export function isHealed(
  origin: Service | null,
  actions: readonly ActionRecord[] | null | undefined,
  alerts: readonly Alert[] | undefined,
): boolean {
  if (!origin) return false
  return (actions ?? []).some(
    (action) =>
      action.target === origin &&
      isConfirmedByRemediation(action) &&
      !alerts?.some(
        (alert) => alert.status === 'firing' && Date.parse(alert.started_at) > Date.parse(action.verified_at ?? ''),
      ),
  )
}
