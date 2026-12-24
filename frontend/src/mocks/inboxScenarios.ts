/**
 * What the mock Inbox holds. Pick one with `?mock=` in the page URL:
 *   alerts-stop  live: the alerts of the two open incidents end one after the other, the street straightens
 *                while both are still open, then each closes. Add `&speed=4` to play it faster
 *   inbox-empty  no open incidents
 *   inbox-one, inbox-three, inbox-many   one, three and six open incidents
 */
import type { Alert, IncidentStatus, IncidentSummary, Service } from '@/types/api'

export interface InboxState {
  incidents: IncidentSummary[]
  alerts: Alert[]
}

const read = (name: string) =>
  typeof window === 'undefined' ? null : new URLSearchParams(window.location.search).get(name)

/** One moment of the live scenario. The last two stand for the 10 quiet minutes, cut short. */
type Beat = { at: number; ends: [incident: string, service?: Service] } | { at: number; closes: string }

const BEATS: Beat[] = [
  { at: 8, ends: ['INC-0019', 'catalog'] },
  { at: 16, ends: ['INC-0019', 'inventory'] },
  { at: 26, ends: ['INC-0001', 'gateway'] },
  { at: 32, ends: ['INC-0001'] },
  { at: 46, closes: 'INC-0019' },
  { at: 54, closes: 'INC-0001' },
]

/** The state `seconds` into the live scenario. Pure, so a test can ask for any moment. */
export function alertsStopAt({ incidents, alerts }: InboxState, seconds: number, startedMs: number): InboxState {
  const past = BEATS.filter((beat) => beat.at <= seconds)
  return {
    incidents: incidents.map((incident) =>
      past.some((beat) => 'closes' in beat && beat.closes === incident.id) ? { ...incident, status: 'resolved' } : incident,
    ),
    alerts: alerts.map((alert) => {
      const beat = past.find(
        (b) => 'ends' in b && b.ends[0] === alert.incident_id && (b.ends[1] === undefined || b.ends[1] === alert.service),
      )
      return beat && alert.status === 'firing'
        ? { ...alert, status: 'resolved', ends_at: new Date(startedMs + beat.at * 1000).toISOString() }
        : alert
    }),
  }
}

let startedMs: number | null = null

/** What the store holds now. Only the live scenario changes it, from the first time a page asks. */
export function playInbox(state: InboxState): InboxState {
  if (read('mock') !== 'alerts-stop') return state
  startedMs ??= Date.now()
  const speed = Number(read('speed')) > 0 ? Number(read('speed')) : 1
  return alertsStopAt(state, ((Date.now() - startedMs) / 1000) * speed, startedMs)
}

const MORE: [id: string, title: string, status: IncidentStatus, services: Service[], opened: string][] = [
  ['INC-0020', 'DatabaseConnectionsHigh on postgres', 'investigating', ['postgres'], '2026-12-16T04:20:00Z'],
  ['INC-0021', 'HighErrorRate on inventory', 'open', ['inventory', 'order'], '2026-12-16T05:05:00Z'],
  ['INC-0022', 'LoginFailures on auth', 'mitigating', ['auth'], '2026-12-16T05:40:00Z'],
  ['INC-0023', 'LatencyP95High on gateway', 'open', ['gateway'], '2026-12-16T06:15:00Z'],
]

/** The store's first state, for the scenario in the URL. */
export function inboxStart({ incidents, alerts }: InboxState): InboxState {
  const scenario = read('mock')
  if (scenario === 'inbox-empty') {
    return {
      incidents: incidents.map((incident) => ({ ...incident, status: 'resolved' })),
      alerts: alerts.map((alert) => ({ ...alert, status: 'resolved', ends_at: alert.ends_at ?? alert.received_at })),
    }
  }
  if (scenario === 'inbox-one') {
    return { incidents: incidents.map((i) => (i.id === 'INC-0001' ? { ...i, status: 'resolved' } : i)), alerts }
  }
  const more = scenario === 'inbox-three' ? MORE.slice(0, 1) : scenario === 'inbox-many' ? MORE : []
  return {
    incidents: [
      ...more
        .map(([id, title, status, services, opened_at]): IncidentSummary => ({
          id, title, status, services, opened_at, severity: id === 'INC-0023' ? 'warning' : 'critical',
          window_start: null, window_end: null, alert_count: services.length,
        }))
        .reverse(),
      ...incidents,
    ],
    alerts: [
      ...more.flatMap(([id, title, , services, opened_at]) =>
        services.map((service): Alert => ({
          id: `ALT-${id.slice(-2)}-${service}`,
          incident_id: id,
          name: title.split(' on ')[0],
          service,
          severity: id === 'INC-0023' ? 'warning' : 'critical',
          status: 'firing',
          started_at: opened_at,
          received_at: opened_at,
          ends_at: null,
          summary: `${title.split(' on ')[0]} for 1m`,
        })),
      ),
      ...alerts,
    ],
  }
}
