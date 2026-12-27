import type { Alert } from '@/types/api'

/**
 * How long, in seconds, an incident goes on taking in alerts. This mirrors the backend setting group_window_s
 * (backend/app/config.py, default 300); the API does not publish it. If the setting is raised, the only effect
 * here is that "Not part of an incident" appears a little early, which is still true.
 */
export const ALERT_GROUP_WINDOW_S = 300

/**
 * How long, in minutes, all of an incident's alerts must have been over before it closes by itself. This mirrors
 * DEFAULT_AUTO_CLOSE_GRACE (backend/app/investigations/service.py); autoCloseGrace.test.mjs compares the two.
 */
export const AUTO_CLOSE_GRACE_MIN = 10

export type AlertPlacement =
  | { kind: 'incident'; incidentId: string }
  /** No incident yet, and one could still take it in. */
  | { kind: 'waiting' }
  /** No incident, and none will take it in. */
  | { kind: 'none' }

type PlacementInput = Pick<Alert, 'incident_id' | 'status'> & { received_at?: string; ends_at?: string | null }

/**
 * Where an alert stands. Every alert is grouped as it arrives, except a held Kubernetes warning, which waits
 * for an incident to open. The backend (ingest/alerts.py, _held_alerts) lets a new incident take such an alert
 * in only if it was received within the window and is still firing or ended within the window.
 * Anything the data cannot show is "none": the one wording that is always true.
 */
export function alertPlacement(alert: PlacementInput, nowMs: number): AlertPlacement {
  if (alert.incident_id) return { kind: 'incident', incidentId: alert.incident_id }

  const windowMs = ALERT_GROUP_WINDOW_S * 1000
  const received = alert.received_at ? Date.parse(alert.received_at) : NaN
  if (Number.isNaN(received) || received < nowMs - windowMs) return { kind: 'none' }

  if (alert.status === 'firing') return { kind: 'waiting' }

  const ended = alert.ends_at ? Date.parse(alert.ends_at) : NaN
  return !Number.isNaN(ended) && ended >= nowMs - windowMs ? { kind: 'waiting' } : { kind: 'none' }
}

export const PLACEMENT_LABELS = {
  waiting: 'Not grouped yet',
  none: 'Not part of an incident',
} as const
