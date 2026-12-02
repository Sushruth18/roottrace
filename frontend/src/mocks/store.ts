import {
  s7EvidenceItems,
  s7IncidentSummary,
  s7Investigation,
  s7PackAlerts,
} from '@/mocks/s7'
import type {
  Alert,
  AlertSeverity,
  EvidenceItem,
  InboxStats,
  IncidentDetail,
  IncidentStatus,
  IncidentSummary,
  Investigation,
  ListAlertsParams,
  NewAlert,
  PostAlertResponse,
} from '@/types/api'

const SEVERITY_RANK: Record<AlertSeverity, number> = {
  info: 0,
  warning: 1,
  critical: 2,
}

let incidentsState: IncidentSummary[] = [{ ...s7IncidentSummary, services: [...s7IncidentSummary.services] }]
let alertsState: Alert[] = s7PackAlerts.map((a) => ({ ...a }))
const investigationsById = new Map<string, Investigation>([[s7Investigation.id, s7Investigation]])
const evidenceByKey = new Map<string, EvidenceItem>(
  s7EvidenceItems.map((item) => [`${item.investigation_id}:${item.id}`, item]),
)

function maxSeverity(a: AlertSeverity, b: AlertSeverity): AlertSeverity {
  return SEVERITY_RANK[a] >= SEVERITY_RANK[b] ? a : b
}

export async function mockListIncidents(status?: IncidentStatus): Promise<IncidentSummary[]> {
  const rows = status
    ? incidentsState.filter((inc) => inc.status === status)
    : incidentsState
  return rows.map((inc) => ({ ...inc, services: [...inc.services] }))
}

export async function mockGetIncident(id: string): Promise<IncidentDetail> {
  const incident = incidentsState.find((inc) => inc.id === id)
  if (!incident) {
    throw new Error(`Incident ${id} not found`)
  }
  const alerts = alertsState.filter((a) => a.incident_id === id)
  const latestInvestigation =
    Array.from(investigationsById.values()).find((inv) => inv.incident_id === id) ?? null
  return {
    incident: { ...incident, services: [...incident.services] },
    alerts: alerts.map((a) => ({ ...a })),
    latest_investigation: latestInvestigation,
  }
}

export async function mockGetInvestigation(id: string): Promise<Investigation> {
  const inv = investigationsById.get(id)
  if (!inv) {
    throw new Error(`Investigation ${id} not found`)
  }
  return inv
}

export async function mockGetEvidence(
  investigationId: string,
  evidenceId: string,
): Promise<EvidenceItem> {
  const item = evidenceByKey.get(`${investigationId}:${evidenceId}`)
  if (!item) {
    throw new Error(`Evidence ${evidenceId} not found in investigation ${investigationId}`)
  }
  return item
}

export async function mockListAlerts(params?: ListAlertsParams): Promise<Alert[]> {
  let rows = alertsState
  if (params?.status) {
    rows = rows.filter((a) => a.status === params.status)
  }
  if (params?.since) {
    const sinceMs = Date.parse(params.since)
    if (!Number.isNaN(sinceMs)) {
      rows = rows.filter((a) => Date.parse(a.started_at) >= sinceMs)
    }
  }
  return [...rows]
    .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))
    .map((a) => ({ ...a }))
}

export async function mockPostAlert(payload: NewAlert): Promise<PostAlertResponse> {
  const nextAlertIndex = alertsState.length + 1
  const alertId = `ALT-${String(nextAlertIndex).padStart(4, '0')}`
  const startedAt = payload.starts_at?.trim() || new Date().toISOString()

  const matchingIncident = incidentsState.find(
    (inc) => inc.status !== 'closed' && inc.services.includes(payload.service),
  )

  let incidentId: string
  if (matchingIncident) {
    incidentId = matchingIncident.id
    matchingIncident.alert_count += 1
    matchingIncident.severity = maxSeverity(matchingIncident.severity, payload.severity)
    if (!matchingIncident.services.includes(payload.service)) {
      matchingIncident.services = [...matchingIncident.services, payload.service]
    }
  } else {
    const nextIncidentIndex = incidentsState.length + 1
    incidentId = `INC-${String(nextIncidentIndex).padStart(4, '0')}`
    const newIncident: IncidentSummary = {
      id: incidentId,
      title: `${payload.name} on ${payload.service}`,
      status: 'open',
      severity: payload.severity,
      opened_at: startedAt,
      alert_count: 1,
      services: [payload.service],
    }
    incidentsState = [newIncident, ...incidentsState]
  }

  const newAlert: Alert = {
    id: alertId,
    incident_id: incidentId,
    name: payload.name,
    service: payload.service,
    severity: payload.severity,
    status: 'firing',
    started_at: startedAt,
    summary: payload.description,
  }
  alertsState = [newAlert, ...alertsState]

  return {
    alert: { ...newAlert },
    incident_id: incidentId,
  }
}

export async function mockGetStats(): Promise<InboxStats> {
  const openIncidents = incidentsState.filter((inc) => inc.status !== 'closed').length
  const totalIncidents = incidentsState.length
  const firingAlerts = alertsState.filter((a) => a.status === 'firing').length
  const totalAlerts = alertsState.length
  const awaitingReview = incidentsState.filter((inc) => inc.status === 'awaiting_review').length

  return {
    open_incidents: openIncidents,
    total_incidents: totalIncidents,
    firing_alerts: firingAlerts,
    total_alerts: totalAlerts,
    awaiting_review: awaitingReview,
    gemini_calls_today: investigationsById.size,
  }
}
