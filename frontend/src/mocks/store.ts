import {
  computeMockAuditHash,
  GENESIS_AUDIT_HASH,
  s7AuditLog,
  s7EvalResults,
  s7EvidenceItems,
  s7IncidentSummary,
  s7Investigation,
  s7PackAlerts,
  s7ProposedAction,
  s7Topology,
} from '@/mocks/s7'
import type {
  ActionApprovalPayload,
  ActionRecord,
  Alert,
  AlertSeverity,
  AuditActor,
  AuditLogEntry,
  AuditLogFilters,
  AuditVerifyResult,
  CitationVerification,
  EvalResults,
  EvidenceFilters,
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
  LlmCallsResponse,
  NewAlert,
  PostAlertResponse,
  ReviewVerdict,
  StartInvestigationResponse,
} from '@/types/api'

const SEVERITY_RANK: Record<AlertSeverity, number> = {
  info: 0,
  warning: 1,
  critical: 2,
}

let incidentsState: IncidentSummary[] = [
  { ...s7IncidentSummary, services: [...s7IncidentSummary.services] },
]
let alertsState: Alert[] = s7PackAlerts.map((a) => ({ ...a }))
const investigationsById = new Map<string, Investigation>([[s7Investigation.id, s7Investigation]])
const evidenceByKey = new Map<string, EvidenceItem>(
  s7EvidenceItems.map((item) => [`${item.investigation_id}:${item.id}`, item]),
)
let actionsState: ActionRecord[] = [{ ...s7ProposedAction, params: { ...s7ProposedAction.params } }]
let auditState: AuditLogEntry[] = s7AuditLog.map((e) => ({ ...e, payload: { ...e.payload } }))

function appendAudit(
  actor: AuditActor,
  event: string,
  entity: string,
  entityId: string,
  payload: Record<string, unknown>,
  actorUserId: string | null = null,
) {
  const last = auditState[auditState.length - 1]
  const prevHash = last ? last.hash : GENESIS_AUDIT_HASH
  const base = {
    at: new Date().toISOString(),
    actor,
    event,
    entity,
    entity_id: entityId,
    payload,
    actor_user_id: actorUserId,
  }
  const hash = computeMockAuditHash(prevHash, base)
  auditState = [
    ...auditState,
    {
      id: (last?.id ?? 0) + 1,
      ...base,
      prev_hash: prevHash,
      hash,
    },
  ]
}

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
  const latest =
    Array.from(investigationsById.values())
      .filter((inv) => inv.incident_id === id)
      .at(-1) ?? null
  return {
    incident: { ...incident, services: [...incident.services] },
    alerts: alerts.map((a) => ({ ...a })),
    latest_investigation: latest
      ? {
          id: latest.id,
          status: latest.status,
          mode: latest.mode,
          started_at: latest.started_at,
          finished_at: latest.finished_at,
        }
      : null,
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

export async function mockListEvidence(
  investigationId: string,
  filters?: EvidenceFilters,
): Promise<EvidenceItem[]> {
  const inv = investigationsById.get(investigationId)
  const verificationMap = new Map<string, CitationVerification>()
  if (inv) {
    for (const hyp of inv.hypotheses) {
      for (const c of hyp.supporting_evidence) {
        if (!verificationMap.has(c.evidence_id)) {
          verificationMap.set(c.evidence_id, c.verification)
        }
      }
      for (const c of hyp.contradicting_evidence) {
        if (!verificationMap.has(c.evidence_id)) {
          verificationMap.set(c.evidence_id, c.verification)
        }
      }
    }
  }

  let items = Array.from(evidenceByKey.values()).filter(
    (item) => item.investigation_id === investigationId,
  )
  if (filters?.type) {
    items = items.filter((item) => item.type === filters.type)
  }
  if (filters?.service) {
    items = items.filter((item) => item.service === filters.service)
  }
  return items.map((item) => ({
    ...item,
    verification: verificationMap.get(item.id) ?? null,
  }))
}

export async function mockListLlmCalls(investigationId: string): Promise<LlmCallsResponse> {
  const inv = investigationsById.get(investigationId)
  const calls = inv?.llm_calls ?? []
  const costs = calls.map((c) => c.est_cost_usd).filter((v): v is number => v !== null)
  return {
    llm_calls: calls,
    totals: {
      calls: calls.length,
      input_tokens: calls.reduce((sum, c) => sum + (c.input_tokens ?? 0), 0),
      output_tokens: calls.reduce((sum, c) => sum + (c.output_tokens ?? 0), 0),
      thinking_tokens: calls.reduce((sum, c) => sum + (c.thinking_tokens ?? 0), 0),
      est_cost_usd: costs.length > 0 ? costs.reduce((sum, c) => sum + c, 0) : null,
    },
  }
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

  appendAudit('user', 'alert.received', 'alert', alertId, {
    incident_id: incidentId,
    name: payload.name,
    service: payload.service,
    severity: payload.severity,
  }, 'USR-0001')

  return {
    alert: { ...newAlert },
    incident_id: incidentId,
  }
}

export async function mockGetStats(): Promise<InboxStats> {
  const openIncidents = incidentsState.filter((inc) => inc.status !== 'resolved').length
  const totalIncidents = incidentsState.length
  const totalAlerts = alertsState.length

  return {
    alerts_last_hour: totalAlerts,
    incidents_last_hour: totalIncidents,
    open_incidents: openIncidents,
    noise_reduction: totalAlerts > 0 ? 1 - totalIncidents / totalAlerts : null,
  }
}

export async function mockRerunInvestigation(
  incidentId: string,
): Promise<StartInvestigationResponse> {
  const incident = incidentsState.find((inc) => inc.id === incidentId)
  if (!incident) {
    throw new Error(`Incident ${incidentId} not found`)
  }
  const nextId = `INV-${String(investigationsById.size + 1).padStart(4, '0')}`
  const existing = Array.from(investigationsById.values())
    .filter((inv) => inv.incident_id === incidentId)
    .at(-1)
  const nowIso = new Date().toISOString()

  if (existing) {
    const cloned: Investigation = {
      ...existing,
      id: nextId,
      started_at: nowIso,
      finished_at: nowIso,
      created_at: nowIso,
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
    appendAudit('system', 'investigation.started', 'investigation', nextId, {
      incident_id: incidentId,
      mode: cloned.mode,
    })
    return { investigation_id: nextId, status: 'queued' }
  }

  const primaryService = incident.services[0] ?? 'gateway'
  const fallback: Investigation = {
    id: nextId,
    incident_id: incidentId,
    status: 'done',
    mode: 'live',
    started_at: nowIso,
    finished_at: nowIso,
    created_at: nowIso,
    error: null,
    model: 'gemini-2.5-flash',
    degraded: false,
    degraded_reason: null,
    summary: `Initial investigation for ${incident.title} on ${primaryService}.`,
    symptom_services: incident.services.slice(1),
    uncertainty: 'No supporting telemetry signals exist yet for this synthetic alert.',
    data_gaps: ['No telemetry pack attached in mock mode for newly submitted alerts.'],
    considered_changes: [],
    evidence_ids: [],
    coverage: {},
    llm_calls: [],
    hallucinated_dropped: 0,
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
  appendAudit('system', 'investigation.started', 'investigation', nextId, {
    incident_id: incidentId,
    mode: 'live',
  })
  return { investigation_id: nextId, status: 'queued' }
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
    const nowIso = new Date().toISOString()
    const cleanNote = payload.note.trim() || null
    const updated = {
      ...target,
      status: VERDICT_TO_STATUS[payload.verdict],
      allowed_verdicts: [],
      review: {
        verdict: payload.verdict,
        corrected_service:
          payload.verdict === 'correct' ? (payload.corrected_service ?? null) : null,
        corrected_category:
          payload.verdict === 'correct' ? (payload.corrected_category ?? null) : null,
        note: cleanNote,
        user: { id: 'USR-0001', name: 'Local Responder' },
        at: nowIso,
      },
      review_note: cleanNote,
      corrected_service:
        payload.verdict === 'correct' ? (payload.corrected_service ?? null) : null,
      corrected_category:
        payload.verdict === 'correct' ? (payload.corrected_category ?? null) : null,
    }
    const nextHypotheses = inv.hypotheses.map((h, i) => (i === idx ? updated : h))
    investigationsById.set(invId, { ...inv, hypotheses: nextHypotheses })
    appendAudit(
      'user',
      'hypothesis.reviewed',
      'hypothesis',
      hypothesisId,
      {
        incident_id: inv.incident_id,
        verdict: payload.verdict,
        status: updated.status,
        note: cleanNote,
      },
      'USR-0001',
    )
    return { hypothesis: updated }
  }
  throw new Error(`Hypothesis ${hypothesisId} not found`)
}

export async function mockListActions(incidentId: string): Promise<ActionRecord[]> {
  return actionsState
    .filter((a) => a.incident_id === incidentId)
    .map((a) => ({ ...a, params: { ...a.params } }))
}

export async function mockDryRunAction(actionId: string): Promise<ActionRecord> {
  const idx = actionsState.findIndex((a) => a.id === actionId)
  if (idx === -1) {
    throw new Error(`Action ${actionId} not found`)
  }
  const current = actionsState[idx]
  if (current.status !== 'proposed') {
    throw new Error(`Cannot dry-run action in status ${current.status}`)
  }

  const updated: ActionRecord = {
    ...current,
    status: 'dry_run_done',
    action_hash: 'sha256:7f4e9b21c8a30d55e1a044d6b83f21c09e12a7b4f8c3d210',
    dry_run_diff: {
      resource: 'Deployment/payment',
      namespace: 'shop',
      from_revision: 7,
      to_revision: 6,
      changes: [
        '- image: shoplite/payment:1.5.0',
        '+ image: shoplite/payment:1.4.0',
      ],
      dry_run_server_side: 'passed',
    },
  }
  actionsState = actionsState.map((a, i) => (i === idx ? updated : a))
  appendAudit(
    'user',
    'action.dry_run',
    'action',
    actionId,
    { incident_id: current.incident_id, action_hash: updated.action_hash },
    'USR-0001',
  )
  return { ...updated }
}

export async function mockDecideAction(
  actionId: string,
  payload: ActionApprovalPayload,
): Promise<ActionRecord> {
  const idx = actionsState.findIndex((a) => a.id === actionId)
  if (idx === -1) {
    throw new Error(`Action ${actionId} not found`)
  }
  const current = actionsState[idx]
  const nowIso = new Date().toISOString()

  if (payload.decision !== 'approve') {
    if (!payload.reason.trim()) {
      throw new Error(`Reason is required to ${payload.decision} an action`)
    }
    const nextStatus = payload.decision === 'block' ? 'blocked' : 'cancelled'
    const approval = {
      id: `APR-${String(Date.now()).slice(-4)}`,
      action_id: actionId,
      user_id: 'USR-0001',
      decision: payload.decision,
      reason: payload.reason.trim(),
      typed_target: null,
      action_hash: current.action_hash,
      nonce: null,
      expires_at: null,
      created_at: nowIso,
    }
    const updated: ActionRecord = {
      ...current,
      status: nextStatus,
      latest_approval: approval,
      result: { decision: payload.decision, reason: payload.reason.trim() },
    }
    actionsState = actionsState.map((a, i) => (i === idx ? updated : a))
    appendAudit(
      'user',
      `action.${payload.decision}`,
      'action',
      actionId,
      { incident_id: current.incident_id, reason: payload.reason.trim() },
      'USR-0001',
    )
    return { ...updated }
  }

  if (current.status !== 'dry_run_done') {
    throw new Error('Dry-run must complete before approving an action')
  }
  if (payload.typed_target !== current.target) {
    throw new Error(`Typed target must exactly match '${current.target}'`)
  }

  const approval = {
    id: `APR-${String(Date.now()).slice(-4)}`,
    action_id: actionId,
    user_id: 'USR-0001',
    decision: 'approve' as const,
    reason: payload.reason?.trim() || null,
    typed_target: payload.typed_target,
    action_hash: current.action_hash,
    nonce: `nonce-${Date.now().toString(16)}`,
    expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
    created_at: nowIso,
  }

  const updated: ActionRecord = {
    ...current,
    status: 'verified',
    latest_approval: approval,
    executed_at: nowIso,
    verified_at: nowIso,
    result: {
      executor: 'roottrace-executor',
      deployment: 'shop/payment',
      rolled_back_to: 'shoplite/payment:1.4.0',
      ready_replicas: '2/2',
    },
    verification: {
      outcome: 'recovered',
      payment_5xx_ratio_before: 0.184,
      payment_5xx_ratio_after: 0.0,
      order_5xx_ratio_after: 0.001,
      gateway_5xx_ratio_after: 0.002,
      window_checked: '2m post-rollback',
    },
  }
  actionsState = actionsState.map((a, i) => (i === idx ? updated : a))

  if (current.hypothesis_id) {
    for (const [invId, inv] of investigationsById.entries()) {
      const hIdx = inv.hypotheses.findIndex((h) => h.id === current.hypothesis_id)
      if (hIdx !== -1) {
        const nextHyps = inv.hypotheses.map((h, i) =>
          i === hIdx
            ? {
                ...h,
                status: 'confirmed_by_remediation' as const,
                allowed_verdicts: [],
              }
            : h,
        )
        investigationsById.set(invId, { ...inv, hypotheses: nextHyps })
      }
    }
  }

  incidentsState = incidentsState.map((inc) =>
    inc.id === current.incident_id ? { ...inc, status: 'resolved' } : inc,
  )

  appendAudit(
    'user',
    'action.approved',
    'action',
    actionId,
    {
      incident_id: current.incident_id,
      typed_target: payload.typed_target,
      action_hash: current.action_hash,
    },
    'USR-0001',
  )
  appendAudit('executor', 'action.verified', 'action', actionId, {
    incident_id: current.incident_id,
    target: current.target,
    outcome: 'recovered',
  })

  return { ...updated }
}

export async function mockListAuditLog(
  filters?: AuditLogFilters,
): Promise<AuditLogEntry[]> {
  let rows = auditState
  if (filters?.actor) {
    rows = rows.filter((entry) => entry.actor === filters.actor)
  }
  if (filters?.entity) {
    const targetEntity = filters.entity.toLowerCase()
    rows = rows.filter((entry) => entry.entity.toLowerCase().includes(targetEntity))
  }
  if (filters?.q) {
    const q = filters.q.toLowerCase()
    rows = rows.filter(
      (entry) =>
        entry.event.toLowerCase().includes(q) ||
        entry.entity.toLowerCase().includes(q) ||
        entry.entity_id.toLowerCase().includes(q) ||
        JSON.stringify(entry.payload).toLowerCase().includes(q),
    )
  }
  if (filters?.since) {
    const sinceMs = Date.parse(filters.since)
    if (!Number.isNaN(sinceMs)) {
      rows = rows.filter((entry) => Date.parse(entry.at) >= sinceMs)
    }
  }
  return rows.map((e) => ({ ...e, payload: { ...e.payload } }))
}

export async function mockVerifyAuditChain(): Promise<AuditVerifyResult> {
  let expectedPrev = GENESIS_AUDIT_HASH
  for (const entry of auditState) {
    const expectedHash = computeMockAuditHash(expectedPrev, {
      at: entry.at,
      actor: entry.actor,
      event: entry.event,
      entity: entry.entity,
      entity_id: entry.entity_id,
      payload: entry.payload,
      actor_user_id: entry.actor_user_id,
    })
    if (entry.prev_hash !== expectedPrev || entry.hash !== expectedHash) {
      return {
        valid: false,
        checked_entries: auditState.length,
        broken_at_id: entry.id,
      }
    }
    expectedPrev = entry.hash
  }
  return {
    valid: true,
    checked_entries: auditState.length,
    broken_at_id: null,
  }
}

export async function mockGetEvalResults(): Promise<EvalResults> {
  return s7EvalResults
}
