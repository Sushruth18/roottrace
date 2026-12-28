import { demoIncident, demoRun, sampleLog } from './codefix'
import { ApiError } from '@/lib/apiError'
import {
  ensureFirstMockRun,
  firstMockRunPlays,
  mockRunIsActive,
  mockRunScenario,
  mockRunState,
  startMockRun,
  type MockRunStepHook,
} from '@/mocks/runPlayer'
import { inboxMockAlerts, inboxMockIncidents } from '@/mocks/inboxMock'
import { inboxStart, playInbox } from '@/mocks/inboxScenarios'
import {
  policyRefusal,
  REASON_GONE_CODE,
  reasonGone,
  serverFields,
  VERSION_REMOVED_RULE,
  versionAlreadyRemoved,
  type MockWorld,
} from '@/mocks/actionRules'
import { DRY_RUN_HASH, dryRunDiff, freshHypotheses, reasonStart, rejected } from '@/mocks/reasonScenarios'
import { applyAuditScenario, auditScenario, validateAuditQuery } from '@/mocks/auditScenarios'
import {
  computeMockAuditHash,
  GENESIS_AUDIT_HASH,
  s7AuditLog,
  s7EvidenceItems,
  s7IncidentSummary,
  s7Investigation,
  s7PackAlerts,
  s7ProposedAction,
  s7Topology,
} from '@/mocks/s7'
import type {
  ActionReasonPayload,
  ActionRecord,
  ActionVerification,
  ApproveActionPayload,
  Alert,
  AlertSeverity,
  AuditActor,
  AuditLogEntry,
  AuditLogFilters,
  AuditVerifyResult,
  CitationVerification,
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
  InvestigationSummary,
  ListAlertsParams,
  LlmCallsResponse,
  NewAlert,
  PostAlertResponse,
  ReviewVerdict,
  StartInvestigationResponse,
} from '@/types/api'

/** The one signed-in person, in reviews, approvals and the audit log (the live API also has one). */
const MOCK_USER_ID = 'd3c3b75b-291e-4292-aee9-8f2b41d77793'

const SEVERITY_RANK: Record<AlertSeverity, number> = {
  info: 0,
  warning: 1,
  critical: 2,
}

// Newest first, as the server sends them. The S7 incident is the oldest.
const start = inboxStart({
  incidents: [...inboxMockIncidents, s7IncidentSummary].map((inc) => ({ ...inc, services: [...inc.services] })),
  alerts: [...inboxMockAlerts, ...s7PackAlerts].map((a) => ({ ...a })),
})
const reasons = reasonStart(auditScenario())
let incidentsState: IncidentSummary[] = start.incidents.map((inc) =>
  reasons.incidentResolved && inc.id === s7IncidentSummary.id ? { ...inc, status: 'resolved' } : inc,
)
let alertsState: Alert[] = start.alerts.map((alert) =>
  reasons.incidentResolved && alert.incident_id === s7IncidentSummary.id
    ? { ...alert, status: 'resolved', ends_at: alert.ends_at ?? '2026-11-30T10:25:00Z' }
    : alert,
)

/** Moves the lists on to now, when the scenario in the URL changes them over time (inboxScenarios.ts). */
function catchUp() {
  const now = playInbox({ incidents: incidentsState, alerts: alertsState })
  incidentsState = now.incidents
  alertsState = now.alerts
}
const investigationsById = new Map<string, Investigation>(reasons.investigations.map((inv) => [inv.id, inv]))
const evidenceByKey = new Map<string, EvidenceItem>(
  reasons.investigations.flatMap((inv) =>
    s7EvidenceItems.map((item) => [`${inv.id}:${item.id}`, { ...item, investigation_id: inv.id }] as const),
  ),
)
evidenceByKey.set(`${demoRun.id}:${demoRun.evidence_ids[0]}`, sampleLog(demoRun.id))
let actionsState: ActionRecord[] = reasons.actions
/**
 * The seed log ends with the first investigation's own record (investigation.started to action.proposed).
 * When that run plays out now, the log holds it at the moments it plays instead (recordRunStep): the seed
 * stops before it. The entries before it are untouched, so the chain still checks out.
 */
function seedAudit(): AuditLogEntry[] {
  if (!firstMockRunPlays()) return s7AuditLog
  const runStarts = s7AuditLog.findIndex(
    (e) => e.event === 'investigation.started' && e.entity_id === s7Investigation.id,
  )
  return runStarts === -1 ? s7AuditLog : s7AuditLog.slice(0, runStarts)
}
let auditState: AuditLogEntry[] = applyAuditScenario(seedAudit(), auditScenario())

function appendAudit(
  actor: AuditActor,
  event: string,
  entity: string,
  entityId: string,
  payload: Record<string, unknown>,
  actorUserId: string | null = null,
  at: string = new Date().toISOString(),
) {
  const last = auditState[auditState.length - 1]
  const prevHash = last ? last.hash : GENESIS_AUDIT_HASH
  const base = {
    at,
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
  catchUp()
  const rows = status
    ? incidentsState.filter((inc) => inc.status === status)
    : incidentsState
  return rows.map((inc) => ({ ...inc, services: [...inc.services] }))
}

/**
 * What a fetch of the investigation sees. A scripted run (?mock=run, see runPlayer.ts) has the status
 * the stream has announced; until it is done there is no answer, and a failed or degraded run never
 * gets one. Any other investigation is returned as stored.
 */
function shown(inv: Investigation): Investigation {
  const run = mockRunState(inv.id)
  if (!run) return inv
  const timing = { status: run.status, started_at: run.startedAt, finished_at: run.finishedAt }
  if (run.status === 'done') return { ...inv, ...timing }
  const reachedScoring = run.status !== 'queued' && run.status !== 'collecting' && run.status !== 'scoring'
  return {
    ...inv,
    ...timing,
    error: run.status === 'failed' ? run.reason : null,
    degraded: run.status === 'degraded',
    degraded_reason: run.status === 'degraded' ? run.reason : null,
    model: null,
    summary: null,
    uncertainty: null,
    considered_changes: [],
    hypotheses: [],
    llm_calls: [],
    // Evidence is stored when scoring ends.
    evidence_ids: reachedScoring ? inv.evidence_ids : [],
  }
}

/** An action is there once its own run has produced an answer: at once, unless a scripted run is playing. */
function answerExists(investigationId: string | null): boolean {
  const run = investigationId === null ? null : mockRunState(investigationId)
  return run === null || run.status === 'done'
}

/**
 * Whether the incident's latest investigation has an answer, as the backend's topology reads it: the origin
 * comes from the latest run's rank 1 only. False while a scripted run has not reached `done`, or after it
 * ended without an answer (a failed re-run included).
 */
function scriptedAnswerExists(incidentId: string = s7IncidentSummary.id): boolean {
  const latest = Array.from(investigationsById.values())
    .filter((inv) => inv.incident_id === incidentId)
    .at(-1)
  if (!latest) return false
  const run = mockRunState(latest.id)
  return run === null || run.status === 'done'
}

/** A fetch takes a moment, so the stream's `done` really does come before the result is in hand. */
const RUN_FETCH_MS = 400
const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/**
 * What a scripted run writes, at the run's own moments: investigation.started when it starts, the Gemini
 * call when Gemini answers (or gives up), and at done the hypotheses and the action it proposes. The
 * proposal's time is the action's created_at, so the Timeline and the audit log tell one story.
 */
function recordRunStep(incidentId: string, investigationId: string): MockRunStepHook {
  let started = false
  return (step, state) => {
    const at = (step === 'done' || step === 'degraded' || step === 'failed' ? state.finishedAt : null) ?? new Date().toISOString()
    if (!started) {
      started = true
      const mode = investigationsById.get(investigationId)?.mode ?? 'bundle'
      appendAudit('system', 'investigation.started', 'investigation', investigationId, { incident_id: incidentId, mode }, null, state.startedAt ?? at)
    }
    if (step === 'verifying' || step === 'degraded') {
      const answered = step === 'verifying'
      appendAudit('gemini', 'llm.called', 'investigation', investigationId, {
        model: 'gemini-2.5-flash',
        purpose: 'investigate',
        status: answered ? 'ok' : 'timeout',
        attempt: answered ? 1 : 3,
      }, null, at)
    }
    if (step !== 'done') return
    const inv = investigationsById.get(investigationId)
    for (const h of inv?.hypotheses ?? []) {
      appendAudit('gemini', 'hypothesis.proposed', 'hypothesis', h.id, {
        incident_id: incidentId,
        service: h.suspected_service,
        category: h.fault_category,
        rank: h.rank,
      }, null, at)
    }
    for (const action of actionsState.filter((a) => a.investigation_id === investigationId)) {
      patchAction(action.id, { created_at: at })
      appendAudit('system', 'action.proposed', 'action', action.id, {
        incident_id: incidentId,
        action_id: action.action_id,
        target: action.target,
      }, null, at)
    }
  }
}

/**
 * The incident's status as the backend sets it from its latest run (investigations/service.py): investigating
 * while it runs, diagnosed after done or degraded, and after a failure diagnosed only if an earlier run of the
 * incident had an answer, else open. Mitigating and resolved are not moved by a run.
 */
function incidentStatus(incident: IncidentSummary, latest: Investigation | null): IncidentStatus {
  const run = latest ? mockRunState(latest.id) : null
  if (!latest || !run || incident.status === 'mitigating' || incident.status === 'resolved') return incident.status
  if (mockRunIsActive(run)) return 'investigating'
  if (run.status !== 'failed') return 'diagnosed'
  const earlierAnswer = Array.from(investigationsById.values()).some(
    (inv) => inv.incident_id === incident.id && inv.id !== latest.id && ['done', 'degraded'].includes(shown(inv).status),
  )
  return earlierAnswer ? 'diagnosed' : 'open'
}

export async function mockGetIncident(id: string): Promise<IncidentDetail> {
  if (id === demoRun.incident_id) return demoIncident
  catchUp()
  const incident = incidentsState.find((inc) => inc.id === id)
  if (!incident) {
    throw new Error(`Incident ${id} not found`)
  }
  ensureFirstMockRun(
    id,
    s7Investigation.id,
    s7Investigation.evidence_ids.length,
    recordRunStep(id, s7Investigation.id),
    s7Investigation.mode ?? 'live',
  )
  const alerts = alertsState.filter((a) => a.incident_id === id)
  const stored =
    Array.from(investigationsById.values())
      .filter((inv) => inv.incident_id === id)
      .at(-1) ?? null
  const latest = stored ? shown(stored) : null
  return {
    incident: {
      ...incident,
      status: incidentStatus(incident, stored),
      services: [...incident.services],
    },
    alerts: alerts.map((a) => ({ ...a })),
    latest_investigation: latest
      ? {
          id: latest.id,
          status: latest.status,
          degraded_reason: latest.degraded_reason,
          mode: latest.mode,
          started_at: latest.started_at,
          finished_at: latest.finished_at,
        }
      : null,
  }
}

/** Every investigation of an incident, newest first, as GET /incidents/{id}/investigations lists them. */
export async function mockListInvestigations(incidentId: string): Promise<InvestigationSummary[]> {
  if (incidentId === demoRun.incident_id) return [demoIncident.latest_investigation!]
  if (!incidentsState.some((inc) => inc.id === incidentId)) {
    throw new Error(`Incident ${incidentId} not found`)
  }
  return Array.from(investigationsById.values())
    .filter((inv) => inv.incident_id === incidentId)
    .reverse()
    .map((stored) => {
      const inv = shown(stored)
      return {
        id: inv.id,
        status: inv.status,
        degraded_reason: inv.degraded_reason,
        mode: inv.mode,
        started_at: inv.started_at,
        finished_at: inv.finished_at,
      }
    })
}

export async function mockGetInvestigation(id: string): Promise<Investigation> {
  if (id === demoRun.id) return demoRun
  const inv = investigationsById.get(id)
  if (!inv) {
    throw new Error(`Investigation ${id} not found`)
  }
  if (mockRunState(id)) await pause(RUN_FETCH_MS)
  return shown(inv)
}

export async function mockListEvidence(
  investigationId: string,
  filters?: EvidenceFilters,
): Promise<EvidenceItem[]> {
  const inv = investigationsById.get(investigationId)
  const run = mockRunState(investigationId)
  // A run stores its evidence when scoring ends.
  if (run && ['queued', 'collecting', 'scoring', 'failed'].includes(run.status)) return []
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
  const run = mockRunState(investigationId)
  const calls = run && run.status !== 'done' ? [] : (inv?.llm_calls ?? [])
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
  catchUp()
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
    .slice(0, params?.limit ?? 100)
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
    received_at: new Date().toISOString(),
    ends_at: null,
    summary: payload.description,
  }
  alertsState = [newAlert, ...alertsState]

  appendAudit('user', 'alert.received', 'alert', alertId, {
    incident_id: incidentId,
    name: payload.name,
    service: payload.service,
    severity: payload.severity,
  }, MOCK_USER_ID)

  return {
    alert: { ...newAlert },
    incident_id: incidentId,
  }
}

export async function mockGetStats(): Promise<InboxStats> {
  catchUp()
  const openIncidents = incidentsState.filter((inc) => inc.status !== 'resolved').length
  // As the backend does: alerts received in the last hour, and the incidents those alerts belong to.
  const hourAgo = Date.now() - 3_600_000
  const recent = alertsState.filter((a) => Date.parse(a.received_at) >= hourAgo)
  const recentIncidents = new Set(recent.map((a) => a.incident_id).filter((id) => id !== null))

  return {
    alerts_last_hour: recent.length,
    incidents_last_hour: recentIncidents.size,
    open_incidents: openIncidents,
    noise_reduction: recent.length > 0 ? 1 - recentIncidents.size / recent.length : null,
  }
}

export async function mockRerunInvestigation(
  incidentId: string,
): Promise<StartInvestigationResponse> {
  if (incidentId === demoRun.incident_id) throw new Error('This sample has a single recorded investigation.')
  const incident = incidentsState.find((inc) => inc.id === incidentId)
  if (!incident) {
    throw new Error(`Incident ${incidentId} not found`)
  }
  const nextId = `INV-${String(investigationsById.size + 1).padStart(4, '0')}`
  const existing = Array.from(investigationsById.values())
    .filter((inv) => inv.incident_id === incidentId)
    .at(-1)
  // Like POST /incidents/{id}/investigations: one run at a time (backend/app/api/investigations.py).
  const running = existing ? mockRunState(existing.id) : null
  if (existing && running && mockRunIsActive(running)) {
    throw new ApiError(409, `investigation ${existing.id} is already ${running.status}`, 'investigation_running')
  }
  const nowIso = new Date().toISOString()

  if (existing) {
    const cloned: Investigation = {
      ...existing,
      id: nextId,
      started_at: nowIso,
      finished_at: nowIso,
      created_at: nowIso,
      status: 'done',
      // A new run knows nothing of what a person decided about the last one.
      hypotheses: incidentId === s7IncidentSummary.id ? freshHypotheses(nextId) : existing.hypotheses,
    }
    investigationsById.set(nextId, cloned)
    if (incidentId === s7IncidentSummary.id) {
      actionsState = [
        ...actionsState,
        {
          ...s7ProposedAction,
          id: `ACT-${String(actionsState.length + 1).padStart(4, '0')}`,
          investigation_id: nextId,
          hypothesis_id: cloned.hypotheses[0].id,
          created_at: nowIso,
        },
      ]
    }
    for (const evId of cloned.evidence_ids) {
      const sourceItem = evidenceByKey.get(`${existing.id}:${evId}`)
      if (sourceItem) {
        evidenceByKey.set(`${nextId}:${evId}`, { ...sourceItem, investigation_id: nextId })
      }
    }
    incident.status = 'diagnosed'
    if (mockRunScenario() === null) {
      appendAudit('system', 'investigation.started', 'investigation', nextId, {
        incident_id: incidentId,
        mode: cloned.mode,
      })
    }
    // A scripted run plays out again instead of finishing at once, and records itself as it goes.
    startMockRun(incidentId, nextId, cloned.evidence_ids.length, recordRunStep(incidentId, nextId), cloned.mode ?? 'live')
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
  if (incidentId === demoRun.incident_id) {
    return { nodes: [{ service: 'inventory', anomaly: 'warning', role: 'unknown' }], edges: [] }
  }
  const incident = incidentsState.find((inc) => inc.id === incidentId)
  if (!incident) {
    throw new Error(`Incident ${incidentId} not found`)
  }
  if (incidentId === s7IncidentSummary.id) {
    return {
      // Like the backend, which draws an origin from an investigation's stored candidates: a
      // scripted run that has not produced an answer has none.
      nodes: s7Topology.nodes.map((n) =>
        n.role === 'origin' && !scriptedAnswerExists() ? { ...n, role: 'unknown' as const } : { ...n },
      ),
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
        user: { id: MOCK_USER_ID, name: 'Local Responder' },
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
      MOCK_USER_ID,
    )
    return { hypothesis: updated }
  }
  throw new Error(`Hypothesis ${hypothesisId} not found`)
}

// ---- Action lifecycle, shaped like the real backend (docs/executor.md) --------------------------
// Dry-run is queued and answers later; approve only approves; execute is a second write; verification
// runs on its own clock and ends in verified, not_verified or unknown. Choose what happens with
// `?mock=` in the page URL: not_verified, unknown, fail (the executor refuses), refuse (approve is
// refused by policy), refuse-execute (approve works, execute is refused), and three for a start gone wrong:
//   lost-execute      the server takes the start but the answer is lost, and reads fail for LOST_NETWORK_MS;
//   expired-approval  the approval lasts EXPIRING_APPROVAL_MS; until then a start is refused as unavailable
//                     (nothing is spent), after it as approval_token_expired;
//   silent-verify     the action is executed and verification never reports.
// Actions whose reason is gone, and the ?mock= states to see them, are in reasonScenarios.ts.
// Every other value, with or without ?mock= (run, audit-long and the rest), ends in verified
// (see scenarioEndings.test.ts).

/** ?mock=lost-execute: how long reads keep failing after the lost answer. */
export const LOST_NETWORK_MS = 8000
/** ?mock=expired-approval: how long the approval lasts. */
export const EXPIRING_APPROVAL_MS = 15_000
/** Until then, reads of the actions fail as if the network were down (?mock=lost-execute). */
let networkDownUntil = 0

const DRY_RUN_MS = 900
const EXECUTE_MS = 3000
const CHECK_EVERY_S = 4
const STABLE_S = 12
const TIMEOUT_S = 40

type ActionListener = () => void
const actionListeners = new Set<ActionListener>()

/** The mock's stand-in for the event stream: called whenever an action changes. */
export function subscribeMockActionEvents(listener: ActionListener): () => void {
  actionListeners.add(listener)
  return () => {
    actionListeners.delete(listener)
  }
}

function mockScenario(): string {
  if (typeof window === 'undefined') return 'verified'
  return new URLSearchParams(window.location.search).get('mock') ?? 'verified'
}

function patchAction(actionId: string, patch: Partial<ActionRecord>): ActionRecord {
  const idx = actionsState.findIndex((a) => a.id === actionId)
  if (idx === -1) throw new ApiError(404, `action '${actionId}' not found`, 'not_found')
  const updated = { ...actionsState[idx], ...patch }
  actionsState = actionsState.map((a, i) => (i === idx ? updated : a))
  actionListeners.forEach((listener) => listener())
  return updated
}

function findAction(actionId: string): ActionRecord {
  const found = actionsState.find((a) => a.id === actionId)
  if (!found) throw new ApiError(404, `action '${actionId}' not found`, 'not_found')
  return found
}

function invalidTransition(status: string, decision: string, allowed: string[]): ApiError {
  return new ApiError(
    409,
    `cannot ${decision} action when status is '${status}' (allowed: ${allowed.join(', ')})`,
    'invalid_transition',
  )
}

function newApproval(
  actionId: string,
  decision: 'approve' | 'block' | 'cancel',
  reason: string | null,
  typedTarget: string | null,
  hash: string | null,
) {
  return {
    id: `apr-${Date.now().toString(16)}`,
    action_id: actionId,
    user_id: MOCK_USER_ID,
    decision,
    reason,
    typed_target: typedTarget,
    action_hash: hash,
    nonce: decision === 'approve' ? `nonce-${Date.now().toString(16)}` : null,
    expires_at:
      decision === 'approve'
        ? new Date(Date.now() + (mockScenario() === 'expired-approval' ? EXPIRING_APPROVAL_MS : 5 * 60_000)).toISOString()
        : null,
    created_at: new Date().toISOString(),
  }
}

/** What the server's rules read (actionRules.ts): the incident's runs as they stand now, and every action. */
function worldOf(incidentId: string): MockWorld {
  return {
    investigations: Array.from(investigationsById.values())
      .filter((inv) => inv.incident_id === incidentId)
      .map(shown),
    actions: actionsState,
    incidentResolved: incidentsState.some((inc) => inc.id === incidentId && inc.status === 'resolved'),
  }
}

/** An action as every response has it, with the server's three read-only fields (_serialize_action_row). */
const actionOut = (action: ActionRecord): ActionRecord => ({
  ...action,
  params: { ...action.params },
  ...serverFields(action, worldOf(action.incident_id)),
})

export async function mockListActions(incidentId: string): Promise<ActionRecord[]> {
  if (Date.now() < networkDownUntil) throw new TypeError('Failed to fetch')
  return actionsState
    .filter((a) => a.incident_id === incidentId && answerExists(a.investigation_id))
    .map(actionOut)
}

/** Like evaluate_policy in queue_dry_run_action: 409, and the action's status stays as it is. */
function refuseByPolicy(action: ActionRecord) {
  const reason = policyRefusal(action, worldOf(action.incident_id).investigations)
  if (reason) throw new ApiError(409, reason, 'policy_denied')
}

/** Like _refuse_if_reason_gone in actions/service.py: blocks the action, records it, and answers 409. */
function refuseIfReasonGone(action: ActionRecord, attempted: 'approve' | 'execute') {
  if (mockScenario() === `gone-on-${attempted}`) {
    // Someone else's rejection lands as this request arrives.
    for (const [id, inv] of investigationsById.entries()) {
      const hypotheses = inv.hypotheses.map((h) => (h.id === action.hypothesis_id ? rejected(h) : h))
      investigationsById.set(id, { ...inv, hypotheses })
    }
  }
  const reason = reasonGone(action, worldOf(action.incident_id))
  if (reason === null) return
  patchAction(action.id, { status: 'blocked', result: { outcome: 'refused', code: REASON_GONE_CODE, reason } })
  appendAudit('system', 'action.blocked', 'action', action.id, {
    action_id: action.action_id,
    target: action.target,
    attempted,
    reason,
    previous_status: action.status,
    new_status: 'blocked',
  }, MOCK_USER_ID)
  throw new ApiError(409, reason, REASON_GONE_CODE)
}

export async function mockDryRunAction(actionId: string): Promise<ActionRecord> {
  const current = findAction(actionId)
  if (current.status !== 'proposed') {
    throw invalidTransition(current.status, 'dry_run', ['proposed'])
  }
  refuseByPolicy(current)
  appendAudit('user', 'action.dry_run_requested', 'action', actionId, { incident_id: current.incident_id }, MOCK_USER_ID)
  // 202: the worker answers later, and the status moves then.
  setTimeout(() => {
    const done = actionsState.some((a) => a.id !== actionId && a.target === current.target && a.executed_at)
    const diff = dryRunDiff(actionId, done)
    // As the worker does (dry_run_action_handler): the action stays proposed, with the reason in its result.
    const reason = versionAlreadyRemoved(current, diff, actionsState)
    if (reason) {
      patchAction(actionId, { dry_run_diff: { refused: VERSION_REMOVED_RULE, reason } })
      appendAudit('system', 'action.blocked', 'action', actionId, {
        action_id: current.action_id,
        target: current.target,
        attempted: 'dry_run',
        rule: VERSION_REMOVED_RULE,
        reason,
        previous_status: 'proposed',
        new_status: 'proposed',
      })
      return
    }
    patchAction(actionId, { status: 'dry_run_done', action_hash: DRY_RUN_HASH, dry_run_diff: diff })
    appendAudit('executor', 'action.dry_run', 'action', actionId, { outcome: 'ok' })
  }, DRY_RUN_MS)
  return actionOut(current)
}

export async function mockApproveAction(
  actionId: string,
  payload: ApproveActionPayload,
): Promise<ActionRecord> {
  const current = findAction(actionId)
  if (current.status !== 'dry_run_done') {
    throw invalidTransition(current.status, 'approve', ['dry_run_done'])
  }
  // The real server trims what was typed; the UI is stricter than that and sends it exact.
  if (payload.typed_target.trim() !== current.target) {
    throw new ApiError(
      422,
      `typed_target '${payload.typed_target}' does not match action target '${current.target}'`,
      'validation_error',
    )
  }
  refuseIfReasonGone(current, 'approve')
  refuseByPolicy(current)
  if (mockScenario() === 'refuse') {
    throw new ApiError(409, "action 'rollback_deployment' on 'payment' is refused by policy", 'policy_denied')
  }
  const approval = newApproval(actionId, 'approve', payload.reason.trim() || null, payload.typed_target, current.action_hash)
  appendAudit('user', 'action.approved', 'action', actionId, { incident_id: current.incident_id, action_hash: current.action_hash }, MOCK_USER_ID)
  return actionOut(patchAction(actionId, { status: 'approved', latest_approval: approval }))
}

export async function mockExecuteAction(actionId: string): Promise<ActionRecord> {
  const current = findAction(actionId)
  if (current.status !== 'approved') {
    throw invalidTransition(current.status, 'execute', ['approved'])
  }
  refuseIfReasonGone(current, 'execute')
  if (mockScenario() === 'refuse-execute') {
    throw new ApiError(409, 'stored approval token has expired', 'approval_token_expired')
  }
  // Like queue_execute_action: a token past its expiry starts nothing.
  const expires = Date.parse(current.latest_approval?.expires_at ?? '')
  if (!Number.isNaN(expires) && Date.now() >= expires) {
    throw new ApiError(409, 'stored approval token has expired', 'approval_token_expired')
  }
  const scenario = mockScenario()
  if (scenario === 'expired-approval') {
    throw new ApiError(503, 'the executor is not taking jobs right now; nothing was started', 'executor_unavailable')
  }
  // lost-execute: the network goes down as the server takes the start, so neither the answer nor the event
  // that follows it reaches the page, and reads fail for a while longer.
  if (scenario === 'lost-execute') networkDownUntil = Date.now() + LOST_NETWORK_MS
  const queued = patchAction(actionId, { status: 'executing' })
  setTimeout(() => finishExecution(actionId, scenario), EXECUTE_MS)
  if (scenario === 'lost-execute') throw new TypeError('Failed to fetch')
  return actionOut(queued)
}

function finishExecution(actionId: string, scenario: string) {
  const nowIso = new Date().toISOString()
  const current = findAction(actionId)
  if (scenario === 'fail') {
    patchAction(actionId, {
      status: 'failed',
      executed_at: null,
      result: {
        outcome: 'refused',
        code: 'stale_approval',
        reason: 'payment is no longer at revision 28 with shoplite:payment-1.5.0',
        replayed: false,
        duration_s: null,
      },
    })
    appendAudit('executor', 'action.blocked', 'action', actionId, { code: 'stale_approval' })
    return
  }
  patchAction(actionId, {
    status: 'executed',
    executed_at: nowIso,
    result: {
      outcome: 'succeeded',
      code: null,
      reason: null,
      replayed: false,
      duration_s: 3,
      from_revision: 28,
      to_revision: 27,
      new_revision: 29,
      new_replicaset: 'payment-d5c6649d5',
    },
    // silent-verify: the verify job never runs, so no record is ever written.
    verification: scenario === 'silent-verify' ? null : verificationRecord(nowIso, scenario, 0),
  })
  appendAudit('executor', 'action.executed', 'action', actionId, { outcome: 'succeeded' })
  if (scenario === 'silent-verify') return
  appendAudit('executor', 'action.verification_started', 'action', actionId, {})
  setTimeout(() => verifyTick(actionId, scenario, 1, Date.now()), CHECK_EVERY_S * 1000)
  void current
}

/** Error ratios by check number: a recovery that takes a few checks, or none. */
const RECOVERING = [0.617, 0.31, 0.08, 0.004, 0, 0, 0, 0]
const FAILING = [0.617, 0.59, 0.07, 0.07, 0.07, 0.07, 0.07, 0.07, 0.07, 0.07]

function verificationRecord(startedAtIso: string, scenario: string, n: number): ActionVerification {
  const at = new Date().toISOString()
  const started = Date.parse(startedAtIso)
  const noData = scenario === 'unknown'
  const series = scenario === 'not_verified' ? FAILING : RECOVERING
  const ratio = series[Math.min(n, series.length - 1)]
  const healthy = !noData && ratio < 0.01
  const services = ['payment', 'order', 'gateway']
  const samples = services.map((service) => ({
    at,
    service,
    err_ratio: noData && service === 'gateway' ? null : service === 'payment' ? ratio : ratio * 0.9,
    p95_s: noData && service === 'gateway' ? null : 0.08 + ratio * 0.4,
    alerts: healthy ? [] : ratio > 0.2 ? ['HighErrorRate'] : ['ProbeFailing'],
  }))
  return {
    outcome: null,
    reason: null,
    next_step: null,
    started_at: startedAtIso,
    deadline_at: new Date(started + TIMEOUT_S * 1000).toISOString(),
    finished_at: null,
    next_check_at: new Date(Date.now() + CHECK_EVERY_S * 1000).toISOString(),
    healthy_since: null,
    interval_s: CHECK_EVERY_S,
    stable_s: STABLE_S,
    timeout_s: TIMEOUT_S,
    thresholds: { error_ratio: 0.01, p95_s: 0.8 },
    samples,
    checks: [],
    blockers: healthy
      ? []
      : noData
        ? [{ kind: 'no_data', text: 'no series for gateway', value: null, metric: 'error_ratio', service: 'gateway' }]
        : [
            {
              kind: 'breach',
              text: `payment 5xx ratio ${(ratio * 100).toFixed(1)}% (needs < 1%)`,
              value: ratio,
              metric: 'error_ratio',
              service: 'payment',
            },
          ],
  }
}

function verifyTick(actionId: string, scenario: string, n: number, startedMs: number) {
  const current = findAction(actionId)
  if (current.status !== 'executed') return
  const startedIso = current.verification?.started_at ?? new Date(startedMs).toISOString()
  const elapsedS = (Date.now() - Date.parse(startedIso)) / 1000
  const next = verificationRecord(startedIso, scenario, n)
  const previous = current.verification
  const healthyNow = next.blockers?.length === 0
  next.healthy_since = healthyNow ? (previous?.healthy_since ?? new Date().toISOString()) : null
  const healthySeconds = next.healthy_since ? (Date.now() - Date.parse(next.healthy_since)) / 1000 : 0

  // Only the verification scenarios time out; every other one (runs, audit, a lost answer) recovers.
  if (scenario === 'not_verified' || scenario === 'unknown') {
    if (elapsedS >= TIMEOUT_S) {
      finishVerification(actionId, next, scenario)
      return
    }
  } else if (healthyNow && healthySeconds >= STABLE_S) {
    finishVerification(actionId, next, 'verified')
    return
  }
  patchAction(actionId, { verification: next })
  setTimeout(() => verifyTick(actionId, scenario, n + 1, startedMs), CHECK_EVERY_S * 1000)
}

function finishVerification(
  actionId: string,
  record: ActionVerification,
  outcome: 'verified' | 'not_verified' | 'unknown',
) {
  const nowIso = new Date().toISOString()
  const done: ActionVerification = {
    ...record,
    outcome,
    finished_at: nowIso,
    next_check_at: null,
    reason:
      outcome === 'verified'
        ? `payment, order, gateway healthy for ${STABLE_S} s: 5xx < 1%, p95 < 0.8 s, no alert firing; payment pods 2/2 Ready on shoplite:payment-1.4.0`
        : outcome === 'not_verified'
          ? 'payment 5xx ratio 7.0% (needs < 1%)'
          : 'no series for gateway: no traffic reached it, or Prometheus could not be read',
    next_step:
      outcome === 'verified'
        ? null
        : outcome === 'not_verified'
          ? 'Check the other ranked hypotheses; rollback may not be the fix.'
          : 'Start the load generator, then check the services again.',
    hypothesis_status: outcome === 'verified' ? 'confirmed_by_remediation' : 'remediation_inconclusive',
  }
  const current = findAction(actionId)
  patchAction(actionId, {
    status: outcome === 'verified' ? 'verified' : 'verification_failed',
    verified_at: outcome === 'verified' ? nowIso : null,
    verification: done,
  })
  appendAudit('executor', outcome === 'verified' ? 'action.verified' : 'action.verification_failed', 'action', actionId, {
    incident_id: current.incident_id,
    outcome,
  })
  moveHypothesis(current, outcome === 'verified')
}

/** The statuses a check's end may move a hypothesis from (_MOVABLE in backend/executor/verify_job.py). */
const MOVABLE: readonly HypothesisStatus[] = ['evidence_verified', 'human_confirmed', 'human_corrected']

type HypothesisListener = (raw: string) => void
const hypothesisListeners = new Set<HypothesisListener>()

/** The mock's stand-in for the stream's `hypothesis.updated`: the raw envelope, as the stream sends it. */
export function subscribeMockHypothesisEvents(listener: HypothesisListener): () => void {
  hypothesisListeners.add(listener)
  return () => {
    hypothesisListeners.delete(listener)
  }
}

/** Like verify_job._finish: sets the hypothesis status, then publishes hypothesis.updated. */
function moveHypothesis(action: ActionRecord, verified: boolean) {
  if (!action.hypothesis_id) return
  const status: HypothesisStatus = verified ? 'confirmed_by_remediation' : 'remediation_inconclusive'
  for (const [invId, inv] of investigationsById.entries()) {
    const hIdx = inv.hypotheses.findIndex((h) => h.id === action.hypothesis_id)
    if (hIdx === -1) continue
    const hypothesis = inv.hypotheses[hIdx]
    if (!MOVABLE.includes(hypothesis.status)) return
    // After a correction the action targets another service than the hypothesis names: its recovery must
    // not turn the corrected-away hypothesis green.
    if (verified && hypothesis.suspected_service !== action.target) return
    const nextHyps = inv.hypotheses.map((h, i) => (i === hIdx ? { ...h, status, allowed_verdicts: [] } : h))
    investigationsById.set(invId, { ...inv, hypotheses: nextHyps })
    const raw = JSON.stringify({
      id: `mock-hyp-${Date.now()}`,
      incident_id: action.incident_id,
      event: 'hypothesis.updated',
      data: { investigation_id: invId, hypothesis_id: hypothesis.id, rank: hypothesis.rank, status },
      at: new Date().toISOString(),
    })
    hypothesisListeners.forEach((listener) => listener(raw))
    return
  }
}

export async function mockDecideAction(
  actionId: string,
  payload: ActionReasonPayload,
): Promise<ActionRecord> {
  const current = findAction(actionId)
  const reason = payload.reason.trim()
  if (!reason) {
    throw new ApiError(422, `reason is required to ${payload.decision} an action`, 'validation_error')
  }
  const allowed =
    payload.decision === 'block' ? ['proposed', 'dry_run_done'] : ['proposed', 'dry_run_done', 'approved']
  if (!allowed.includes(current.status)) {
    throw invalidTransition(current.status, payload.decision, allowed)
  }
  const approval = newApproval(actionId, payload.decision, reason, null, current.action_hash)
  appendAudit('user', `action.${payload.decision === 'block' ? 'blocked' : 'cancelled'}`, 'action', actionId, { incident_id: current.incident_id }, MOCK_USER_ID)
  return actionOut(
    patchAction(actionId, {
      status: payload.decision === 'block' ? 'blocked' : 'cancelled',
      latest_approval: approval,
    }),
  )
}

/** Like GET /api/audit: newest first, exact actor and entity, before_id paging, 422 on a bad query. */
export async function mockListAuditLog(
  filters?: AuditLogFilters,
): Promise<AuditLogEntry[]> {
  const { sinceMs, limit } = validateAuditQuery(filters)
  let rows = [...auditState].sort((a, b) => b.id - a.id)
  if (filters?.actor) rows = rows.filter((entry) => entry.actor === filters.actor)
  if (filters?.entity) rows = rows.filter((entry) => entry.entity === filters.entity)
  if (sinceMs !== null) rows = rows.filter((entry) => Date.parse(entry.at) >= sinceMs)
  if (filters?.q) {
    const q = filters.q.toLowerCase()
    rows = rows.filter(
      (entry) =>
        entry.event.toLowerCase().includes(q) ||
        entry.entity_id.toLowerCase().includes(q) ||
        JSON.stringify(entry.payload).toLowerCase().includes(q),
    )
  }
  if (filters?.before_id !== undefined) {
    const beforeId = filters.before_id
    rows = rows.filter((entry) => entry.id < beforeId)
  }
  return rows.slice(0, limit).map((e) => ({ ...e, payload: { ...e.payload } }))
}

/** Like GET /api/audit/verify: walks the chain and stops at the first entry that does not check out. */
export async function mockVerifyAuditChain(): Promise<AuditVerifyResult> {
  let expectedPrev = GENESIS_AUDIT_HASH
  let checked = 0
  for (const entry of auditState) {
    checked += 1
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
      return { valid: false, checked_entries: checked, broken_at_id: entry.id }
    }
    expectedPrev = entry.hash
  }
  return { valid: true, checked_entries: checked, broken_at_id: null }
}
