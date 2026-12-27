import { useAlerts, useIncidents } from '@/lib/queries'
import { ALERT_LIST_LIMIT, buildStreet, FIRING_LIST_LIMIT, knownAlerts, type Street } from '@/lib/street'

export interface StreetView {
  /** Null while the first answer is on its way, and when the incidents never loaded. */
  street: Street | null
  isLoading: boolean
  error: unknown
  /** What is shown is old: the last refresh of this list failed. The shaking rests on the alerts, so they count too. */
  stale: 'incidents' | 'alerts' | null
  retry: () => void
}

/**
 * The street, from the lists the Inbox already reads. The alert list holds the newest 100, so when it is (nearly)
 * full the firing alerts are asked for on their own too: one that has fired for long can be off the list's end.
 */
export function useStreet(): StreetView {
  const incidents = useIncidents()
  const alerts = useAlerts()
  // A little before the list is full, so the answer is there by the time it is needed.
  const nearlyFull = (alerts.data?.length ?? 0) >= ALERT_LIST_LIMIT * 0.8
  const firing = useAlerts({ status: 'firing', limit: FIRING_LIST_LIMIT }, nearlyFull)
  const firingPending = nearlyFull && firing.isPending

  // Nothing is said until the alerts are in as well, or the street would say one thing and then another.
  const isLoading = incidents.isPending || (!incidents.isError && (alerts.isPending || firingPending))
  return {
    street: incidents.data && !isLoading ? buildStreet(incidents.data, knownAlerts(alerts.data, firing.data)) : null,
    isLoading,
    error: incidents.error ?? alerts.error,
    stale:
      incidents.isError && incidents.data ? 'incidents' : incidents.data && alerts.isError && alerts.data ? 'alerts' : null,
    retry: () => {
      void incidents.refetch()
      void alerts.refetch()
    },
  }
}
