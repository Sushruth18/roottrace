/**
 * The rest of a busy inbox, in the shapes the live API returns (GET /api/incidents, GET /api/alerts), taken from
 * INC-0015 to INC-0018 and the held Kubernetes warnings of the live demo run: resolved incidents, one more open
 * one, and alerts that never joined an incident (a held Kubernetes warning that no incident took in).
 */
import type { Alert, AlertSeverity, IncidentSummary, Service } from '@/types/api'

type Row = [id: string, incident: string | null, name: string, service: Service, severity: AlertSeverity, at: string, summary: string]

const RECEIVED_AFTER_S = 10

function alert([id, incident, name, service, severity, at, summary]: Row, ends: 'resolved' | 'firing'): Alert {
  const received = new Date(Date.parse(at) + RECEIVED_AFTER_S * 1000).toISOString()
  return {
    id,
    incident_id: incident,
    name,
    service,
    severity,
    status: ends,
    started_at: at,
    received_at: received,
    ends_at: ends === 'resolved' ? new Date(Date.parse(received) + 3 * 60_000).toISOString() : null,
    summary,
  }
}

const incident = (
  id: string,
  title: string,
  status: IncidentSummary['status'],
  severity: AlertSeverity,
  opened_at: string,
  alert_count: number,
  services: Service[],
): IncidentSummary => ({ id, title, status, severity, opened_at, window_start: null, window_end: null, alert_count, services })

export const inboxMockIncidents: IncidentSummary[] = [
  incident('INC-0019', 'HighErrorRate on inventory', 'open', 'critical', '2026-12-15T09:12:00Z', 2, ['inventory', 'catalog']),
  incident('INC-0018', 'HighErrorRate on order', 'resolved', 'critical', '2026-12-13T13:36:08Z', 4, ['payment', 'order', 'gateway']),
  incident('INC-0017', 'HighErrorRate on payment', 'resolved', 'critical', '2026-12-13T12:21:58Z', 4, ['payment', 'gateway', 'order']),
  incident('INC-0016', 'HighErrorRate on gateway', 'resolved', 'critical', '2026-12-11T17:20:18Z', 4, ['payment', 'gateway', 'order']),
  incident('INC-0015', 'Checkout feels slow for some customers on gateway', 'resolved', 'warning', '2026-12-07T14:01:43Z', 1, ['gateway']),
]

const OPEN: Row[] = [
  ['ALT-0101', 'INC-0019', 'HighErrorRate', 'inventory', 'critical', '2026-12-15T09:12:00Z', 'inventory 5xx ratio 11.2% > 2% for 1m'],
  ['ALT-0102', 'INC-0019', 'LatencyP95High', 'catalog', 'warning', '2026-12-15T09:13:10Z', 'catalog p95 latency 1.2 s > 800 ms for 2m'],
]

const RESOLVED: Row[] = [
  ['ALT-0111', 'INC-0018', 'HighErrorRate', 'payment', 'critical', '2026-12-13T13:36:08Z', 'payment 5xx ratio 19.1% > 2% for 1m'],
  ['ALT-0112', 'INC-0018', 'HighErrorRate', 'order', 'critical', '2026-12-13T13:36:20Z', 'order 5xx ratio 14.7% > 2% for 1m'],
  ['ALT-0113', 'INC-0018', 'HighErrorRate', 'gateway', 'critical', '2026-12-13T13:36:45Z', 'gateway 5xx ratio 8.3% > 2% for 1m'],
  ['ALT-0114', 'INC-0018', 'LatencyP95High', 'gateway', 'warning', '2026-12-13T13:37:12Z', 'gateway p95 latency 980 ms > 800 ms for 2m'],
  ['ALT-0121', 'INC-0017', 'HighErrorRate', 'payment', 'critical', '2026-12-13T12:21:58Z', 'payment 5xx ratio 18.4% > 2% for 1m'],
  ['ALT-0122', 'INC-0017', 'HighErrorRate', 'order', 'critical', '2026-12-13T12:22:10Z', 'order 5xx ratio 15.8% > 2% for 1m'],
  ['ALT-0123', 'INC-0017', 'HighErrorRate', 'gateway', 'critical', '2026-12-13T12:22:40Z', 'gateway 5xx ratio 7.9% > 2% for 1m'],
  ['ALT-0124', 'INC-0017', 'ProbeFailing', 'payment', 'warning', '2026-12-13T12:23:02Z', '3 failed probes within 60 s on pod payment-b85b4687d-xbkm4'],
  ['ALT-0131', 'INC-0016', 'HighErrorRate', 'gateway', 'critical', '2026-12-11T17:20:18Z', 'gateway 5xx ratio 6.5% > 2% for 1m'],
  ['ALT-0132', 'INC-0016', 'HighErrorRate', 'order', 'critical', '2026-12-11T17:20:40Z', 'order 5xx ratio 13.0% > 2% for 1m'],
  ['ALT-0133', 'INC-0016', 'HighErrorRate', 'payment', 'critical', '2026-12-11T17:21:02Z', 'payment 5xx ratio 17.7% > 2% for 1m'],
  ['ALT-0134', 'INC-0016', 'ProbeFailing', 'order', 'warning', '2026-12-11T17:21:30Z', '3 failed probes within 60 s on pod order-6f9c4d7b8-q2n5k'],
  ['ALT-0141', 'INC-0015', 'CheckoutSlow', 'gateway', 'warning', '2026-12-07T14:01:43Z', 'Checkout feels slow for some customers'],
  // Held Kubernetes warnings that no incident took in: no incident, days old.
  ['ALT-0151', null, 'ProbeFailing', 'payment', 'warning', '2026-12-13T13:47:56Z', '3 failed probes within 60 s on pod payment-d5c6649d5-6k4x9'],
  ['ALT-0152', null, 'ContainerRestarting', 'order', 'warning', '2026-12-12T08:03:11Z', 'container order restarted 3 times in 10 min'],
  ['ALT-0153', null, 'ProbeFailing', 'catalog', 'warning', '2026-12-09T21:40:25Z', '3 failed probes within 60 s on pod catalog-7c8d9f6b5-m4x2p'],
  ['ALT-0154', null, 'ProbeFailing', 'inventory', 'warning', '2026-12-04T15:00:52Z', '3 failed probes within 60 s on pod inventory-5d6b7c8f9-z8w3t'],
]

export const inboxMockAlerts: Alert[] = [...OPEN.map((r) => alert(r, 'firing')), ...RESOLVED.map((r) => alert(r, 'resolved'))]
