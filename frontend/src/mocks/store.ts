import {
  s7EvidenceItems,
  s7IncidentSummary,
  s7Investigation,
  s7PackAlerts,
  s7Topology,
} from '@/mocks/s7'
import type {
  Alert,
  AlertSeverity,
  EvidenceItem,
  HypothesisReviewPayload,
  HypothesisReviewResponse,
  HypothesisStatus,
  InboxStats,
  IncidentDetail,
  IncidentStatus,
  IncidentSummary,
  IncidentTopology,
  Investigation,
  ListAlertsParams,
  NewAlert,
  PostAlertResponse,
  ReviewVerdict,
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
    Array.from(investigationsById.values())
      .filter((inv) => inv.incident_id === id)
      .at(-1) ?? null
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
    (inc) => inc.status !== 'resolved' && inc.services.includes(payload.service),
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
  const openIncidents = incidentsState.filter((inc) => inc.status !== 'resolved').length
  const totalIncidents = incidentsState.length
  const firingAlerts = alertsState.filter((a) => a.status === 'firing').length
  const totalAlerts = alertsState.length
  const awaitingReview = incidentsState.filter((inc) => inc.status === 'diagnosed').length

  return {
    open_incidents: openIncidents,
    total_incidents: totalIncidents,
    firing_alerts: firingAlerts,
    total_alerts: totalAlerts,
    awaiting_review: awaitingReview,
    gemini_calls_today: investigationsById.size,
  }
}

export async function mockRerunInvestigation(incidentId: string): Promise<Investigation> {
  const incident = incidentsState.find((inc) => inc.id === incidentId)
  if (!incident) {
    throw new Error(`Incident ${incidentId} not found`)
  }
  const nextId = `INV-${String(investigationsById.size + 1).padStart(4, '0')}`
  const existing = Array.from(investigationsById.values())
    .filter((inv) => inv.incident_id === incidentId)
    .at(-1)

  if (existing) {
    const cloned: Investigation = {
      ...existing,
      id: nextId,
      created_at: new Date().toISOString(),
      status: 'done',
    }
    investigationsById.set(nextId, cloned)
    for (const evId of cloned.evidence_ids) {
      const sourceItem = evidenceByKey.get(`${existing.id}:${evId}`)
      if (sourceItem) {
        evidenceByKey.set(`${nextId}:${evId}`, { ...sourceItem, investigation_id: nextId })
      }
    }
    incident.status = 'diagnosed'
    return cloned
  }

  const primaryService = incident.services[0] ?? 'gateway'
  const fallback: Investigation = {
    id: nextId,
    incident_id: incidentId,
    status: 'done',
    created_at: new Date().toISOString(),
    model: 'gemini-2.5-flash',
    degraded: false,
    evidence_ids: [],
    coverage: {
      gateway: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
      auth: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
      catalog: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
      order: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
      payment: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
      inventory: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
      postgres: { metrics: 'missing', logs: 'missing', traces: 'missing', events: 'missing' },
    },
    hallucinated_dropped: 0,
    result: {
      summary: `Initial automated investigation for ${incident.title} on ${primaryService}.`,
      symptom_services: incident.services.slice(1),
      hypotheses: [
        {
          rank: 1,
          suspected_service: primaryService,
          fault_category: 'unknown',
          mechanism: `Manual alert triggered investigation on ${primaryService}.`,
          supporting_evidence: [],
          contradicting_evidence: [],
          missing_evidence: ['Telemetry pack not yet collected for manual mock incident.'],
          related_change_ids: [],
          causality_note: 'No frozen telemetry bundle is attached to this manual alert.',
          confidence: 'low',
          confirm_by: `Inspect live metrics and logs for ${primaryService}.`,
        },
      ],
      considered_changes: [],
      data_gaps: ['No telemetry pack attached in mock mode for newly submitted alerts.'],
      uncertainty: 'No supporting telemetry signals exist yet for this synthetic alert.',
      evidence_requests: [],
      recommended_next_step: `Verify ${primaryService} health before taking action.`,
      proposed_action: {
        action_id: 'none',
        target: primaryService,
        rationale: 'Insufficient evidence for automated remediation.',
        expected_effect: 'No cluster changes performed.',
        risk: 'low',
      },
    },
    hypotheses: [
      {
        id: `HYP-${nextId}-1`,
        rank: 1,
        suspected_service: primaryService,
        fault_category: 'unknown',
        mechanism: `Manual alert triggered investigation on ${primaryService}.`,
        supporting_evidence: [],
        contradicting_evidence: [],
        missing_evidence: ['Telemetry pack not yet collected for manual mock incident.'],
        related_change_ids: [],
        causality_note: 'No frozen telemetry bundle is attached to this manual alert.',
        confidence: 'low',
        confirm_by: `Inspect live metrics and logs for ${primaryService}.`,
        status: 'unsupported',
        confidence_breakdown: {
          verified_share: 0,
          scorer_agreement: 0,
          coverage: 0,
          model_label: 'low',
          contradiction_penalty: 0,
        },
      },
    ],
  }
  investigationsById.set(nextId, fallback)
  incident.status = 'diagnosed'
  return fallback
}

const VERDICT_TO_STATUS: Record<ReviewVerdict, HypothesisStatus> = {
  confirm: 'human_confirmed',
  correct: 'human_corrected',
  reject: 'human_rejected',
}

export async function mockGetTopology(incidentId: string): Promise<IncidentTopology> {
  const incident = incidentsState.find((inc) => inc.id === incidentId)
  if (!incident) {
    throw new Error(`Incident ${incidentId} not found`)
  }
  if (incidentId === s7IncidentSummary.id) {
    return {
      nodes: s7Topology.nodes.map((n) => ({ ...n })),
      edges: s7Topology.edges.map((e) => ({ ...e })),
    }
  }
  return {
    nodes: s7Topology.nodes.map((n) => ({
      service: n.service,
      anomaly: incident.services.includes(n.service) ? 'warning' : 'none',
      role: incident.services.includes(n.service) ? 'unknown' : 'healthy',
    })),
    edges: s7Topology.edges.map((e) => ({
      from: e.from,
      to: e.to,
      error_rate: null,
      p95: null,
    })),
  }
}

export async function mockReviewHypothesis(
  hypothesisId: string,
  payload: HypothesisReviewPayload,
): Promise<HypothesisReviewResponse> {
  for (const [invId, inv] of investigationsById.entries()) {
    const idx = inv.hypotheses.findIndex((h) => h.id === hypothesisId)
    if (idx === -1) continue

    const target = inv.hypotheses[idx]
    const updated = {
      ...target,
      status: VERDICT_TO_STATUS[payload.verdict],
      review_note: payload.note.trim() || null,
      corrected_service:
        payload.verdict === 'correct' ? (payload.corrected_service ?? null) : null,
      corrected_category:
        payload.verdict === 'correct' ? (payload.corrected_category ?? null) : null,
    }
    const nextHypotheses = inv.hypotheses.map((h, i) => (i === idx ? updated : h))
    investigationsById.set(invId, { ...inv, hypotheses: nextHypotheses })
    return { hypothesis: updated }
  }
  throw new Error(`Hypothesis ${hypothesisId} not found`)
}
