import type { Alert, IncidentSummary } from '@/types/api'

const MIN = 60_000
const DAY = 86_400_000

/** An alert as the list endpoint returns it, with times relative to now so the age rules hold on any day. */
export function alertAt(n: number, over: Partial<Alert> = {}, ageMs = n * MIN): Alert {
  const started = new Date(Date.now() - ageMs).toISOString()
  return {
    id: `alert-${String(n).padStart(3, '0')}`,
    incident_id: 'INC-0002',
    name: `Alert number ${n}`,
    service: 'payment',
    severity: 'warning',
    status: 'resolved',
    started_at: started,
    received_at: started,
    ends_at: new Date(Date.now() - ageMs + 2 * MIN).toISOString(),
    summary: `Summary of alert ${n}`,
    ...over,
  }
}

/** Twenty-five alerts, newest first, as the endpoint returns them. */
export const manyAlerts: Alert[] = Array.from({ length: 25 }, (_, i) => alertAt(i + 1, {}, (i + 1) * 10 * MIN))

export const daysOld = (days: number) => days * DAY

export function incidentOf(id: string, status: IncidentSummary['status'], opened: string, over: Partial<IncidentSummary> = {}): IncidentSummary {
  return {
    id,
    title: `Title of ${id}`,
    status,
    severity: 'critical',
    opened_at: opened,
    window_start: null,
    window_end: null,
    alert_count: 3,
    services: ['payment'],
    ...over,
  }
}
