import { mockWrite, mockFix, sampleCode, hasCodeSample, unavailableCode } from '@/mocks/codefix'
import type { CodeResponse, CodeFixResponse, ApproveCodeFixRequest, RejectCodeFixRequest } from '@/types/codefix'
import { ApiError } from '@/lib/apiError'
import { API_BASE_URL, USE_MOCKS } from '@/lib/config'
import {
  mockApproveAction,
  mockDecideAction,
  mockDryRunAction,
  mockExecuteAction,
  mockGetIncident,
  mockGetInvestigation,
  mockGetStats,
  mockGetTopology,
  mockListActions,
  mockListAlerts,
  mockListAuditLog,
  mockListEvidence,
  mockListIncidents,
  mockListInvestigations,
  mockListLlmCalls,
  mockPostAlert,
  mockRerunInvestigation,
  mockReviewHypothesis,
  mockVerifyAuditChain,
} from '@/mocks/store'
import type {
  ActionReasonPayload,
  ActionRecord,
  ApproveActionPayload,
  Alert,
  AlertSeverity,
  AlertStatus,
  AuditLogEntry,
  AuditLogFilters,
  AuditVerifyResult,
  Challenge,
  SecondOpinion,
  CitationVerification,
  Confidence,
  CoverageMatrix,
  EvalResults,
  EvidenceFilters,
  EvidenceId,
  EvidenceItem,
  FaultCategory,
  HypothesisReviewInfo,
  HypothesisReviewPayload,
  HypothesisReviewResponse,
  HypothesisStatus,
  HypothesisView,
  InboxStats,
  IncidentDetail,
  IncidentStatus,
  IncidentSummary,
  IncidentTopology,
  Investigation,
  InvestigationStatus,
  InvestigationSummary,
  ListAlertsParams,
  LlmCall,
  LlmCallsResponse,
  NewAlert,
  PostAlertResponse,
  ReviewVerdict,
  Service,
  StartInvestigationResponse,
  TelemetryInfo,
  Verdict,
  VerifiedCitation,
} from '@/types/api'

export { ApiError }

async function parseError(res: Response, method: string, path: string): Promise<ApiError> {
  try {
    const body = (await res.json()) as {
      error?: { code?: string; message?: string }
      detail?: unknown
      message?: unknown
    }
    if (body?.error?.message) {
      return new ApiError(res.status, body.error.message, body.error.code)
    }
    if (typeof body?.detail === 'string' && body.detail.trim()) {
      return new ApiError(res.status, body.detail)
    }
    if (typeof body?.message === 'string' && body.message.trim()) {
      return new ApiError(res.status, body.message)
    }
  } catch {
    // ignore non-JSON error body
  }
  return new ApiError(res.status, `${method} ${path} failed: ${res.status} ${res.statusText}`)
}

export async function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}/api${path}`, {
    ...init,
    headers: { Accept: 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    throw await parseError(res, 'GET', path)
  }
  return (await res.json()) as T
}

export async function apiPost<TBody, TResponse>(
  path: string,
  body: TBody,
  init?: RequestInit,
): Promise<TResponse> {
  const res = await fetch(`${API_BASE_URL}/api${path}`, {
    method: 'POST',
    ...init,
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      ...init?.headers,
    },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    throw await parseError(res, 'POST', path)
  }
  return (await res.json()) as TResponse
}

interface RawAlertOut {
  id: string
  incident_id: string | null
  name: string
  service: string | null
  severity: string | null
  status: string
  description: string | null
  starts_at: string
  received_at: string
  ends_at: string | null
}

interface RawIncidentSummary {
  id: string
  title: string
  status: string
  severity: string | null
  window_start: string | null
  window_end: string | null
  alert_count: number
  services: string[]
  first_alert_at: string | null
  last_alert_at: string | null
}

interface RawIncidentDetail {
  incident: RawIncidentSummary
  alerts: RawAlertOut[]
  latest_investigation: InvestigationSummary | null
}

interface RawCitationOut {
  evidence_id: string
  role: 'support' | 'contradiction'
  claim: string | null
  verification: string
}

interface RawHypothesisOut {
  id: string
  rank: number
  service: string
  category: string
  mechanism: string
  causality_note: string | null
  confirm_by: string | null
  status: string
  confidence: { level: string | null; score: number | null }
  confidence_breakdown: {
    verified_share: number
    scorer_agreement: number
    coverage: number
    model_label: string
    contradiction_penalty: number
  } | null
  missing_evidence: string[]
  citations: RawCitationOut[]
  allowed_verdicts?: ReviewVerdict[]
  review?: HypothesisReviewInfo | null
}

interface RawConsideredChangeOut {
  change_event_id: string
  evidence_id: string | null
  service: string | null
  kind: string
  at: string
  verdict: string
  reason: string
}

interface RawInvestigationDetailOut {
  id: string
  incident_id: string
  status: InvestigationStatus
  degraded_reason?: string | null
  mode: string | null
  telemetry?: TelemetryInfo | null
  started_at: string | null
  finished_at: string | null
  error: string | null
  summary: string | null
  uncertainty: string | null
  symptom_services: string[]
  coverage: CoverageMatrix
  candidates: { service: Service; score: number; onset?: string }[]
  hypotheses: RawHypothesisOut[]
  considered_changes: RawConsideredChangeOut[]
  data_gaps: string[]
  llm_calls: LlmCall[]
  hallucinated_dropped: number | null
}

function normalizeAlert(raw: RawAlertOut): Alert {
  const severity: AlertSeverity =
    raw.severity === 'critical' || raw.severity === 'warning' || raw.severity === 'info'
      ? raw.severity
      : 'warning'
  const status: AlertStatus = raw.status === 'resolved' ? 'resolved' : 'firing'
  return {
    id: raw.id,
    incident_id: raw.incident_id,
    name: raw.name,
    service: raw.service ? (raw.service as Service) : null,
    severity,
    status,
    started_at: raw.starts_at,
    received_at: raw.received_at,
    ends_at: raw.ends_at ?? null,
    summary: raw.description ?? '',
  }
}

function normalizeIncidentSummary(raw: RawIncidentSummary): IncidentSummary {
  const severity: AlertSeverity =
    raw.severity === 'critical' || raw.severity === 'warning' || raw.severity === 'info'
      ? raw.severity
      : 'warning'
  return {
    id: raw.id,
    title: raw.title,
    status: raw.status as IncidentStatus,
    severity,
    first_alert_at: raw.first_alert_at,
    opened_at: raw.first_alert_at ?? raw.window_start ?? '',
    window_start: raw.window_start,
    window_end: raw.window_end,
    alert_count: raw.alert_count,
    services: raw.services as Service[],
  }
}

function normalizeHypothesis(raw: RawHypothesisOut): HypothesisView {
  const supporting: VerifiedCitation[] = []
  const contradicting: VerifiedCitation[] = []

  for (const c of raw.citations ?? []) {
    const item: VerifiedCitation = {
      evidence_id: c.evidence_id,
      claim: c.claim ?? '',
      verification: c.verification as CitationVerification,
    }
    if (c.role === 'contradiction') {
      contradicting.push(item)
    } else {
      supporting.push(item)
    }
  }

  const level = raw.confidence?.level
  const confidence: Confidence =
    level === 'high' || level === 'medium' || level === 'low' ? level : 'low'

  return {
    id: raw.id,
    rank: raw.rank,
    suspected_service: raw.service as Service,
    fault_category: raw.category as FaultCategory,
    mechanism: raw.mechanism,
    causality_note: raw.causality_note,
    confirm_by: raw.confirm_by,
    status: raw.status as HypothesisStatus,
    confidence,
    confidence_score: raw.confidence?.score ?? null,
    confidence_breakdown: raw.confidence_breakdown ?? null,
    missing_evidence: raw.missing_evidence ?? [],
    supporting_evidence: supporting,
    contradicting_evidence: contradicting,
    allowed_verdicts: raw.allowed_verdicts,
    review: raw.review ?? null,
    review_note: raw.review?.note ?? null,
    corrected_service: raw.review?.corrected_service ?? null,
    corrected_category: raw.review?.corrected_category ?? null,
  }
}

export async function listIncidents(status?: IncidentStatus): Promise<IncidentSummary[]> {
  if (USE_MOCKS) return mockListIncidents(status)
  const qs = status ? `?status=${encodeURIComponent(status)}` : ''
  const rows = await apiGet<RawIncidentSummary[]>(`/incidents${qs}`)
  return rows.map(normalizeIncidentSummary)
}

export async function getIncident(id: string): Promise<IncidentDetail> {
  if (USE_MOCKS) return mockGetIncident(id)
  const raw = await apiGet<RawIncidentDetail>(`/incidents/${encodeURIComponent(id)}`)
  return {
    incident: normalizeIncidentSummary(raw.incident),
    alerts: raw.alerts.map(normalizeAlert),
    latest_investigation: raw.latest_investigation,
  }
}

export async function listEvidence(
  investigationId: string,
  filters?: EvidenceFilters,
): Promise<EvidenceItem[]> {
  if (USE_MOCKS) return mockListEvidence(investigationId, filters)
  const search = new URLSearchParams({ investigation_id: investigationId })
  if (filters?.type) search.set('type', filters.type)
  if (filters?.service) search.set('service', filters.service)
  return apiGet<EvidenceItem[]>(`/evidence?${search.toString()}`)
}

/** Every run of an incident, newest first. */
export async function listInvestigations(incidentId: string): Promise<InvestigationSummary[]> {
  if (USE_MOCKS) return mockListInvestigations(incidentId)
  return apiGet<InvestigationSummary[]>(`/incidents/${encodeURIComponent(incidentId)}/investigations`)
}

export async function getInvestigation(id: string): Promise<Investigation> {
  if (USE_MOCKS) return mockGetInvestigation(id)
  const [raw, evidenceItems] = await Promise.all([
    apiGet<RawInvestigationDetailOut>(`/investigations/${encodeURIComponent(id)}`),
    listEvidence(id).catch(() => [] as EvidenceItem[]),
  ])
  const lastCallModel =
    raw.llm_calls && raw.llm_calls.length > 0
      ? raw.llm_calls[raw.llm_calls.length - 1].model
      : null

  return {
    id: raw.id,
    incident_id: raw.incident_id,
    status: raw.status,
    mode: raw.mode,
    telemetry: raw.telemetry ?? null,
    started_at: raw.started_at,
    finished_at: raw.finished_at,
    created_at: raw.started_at,
    error: raw.error,
    model: lastCallModel,
    degraded: raw.status === 'degraded',
    degraded_reason: raw.degraded_reason ?? null,
    summary: raw.summary ?? null,
    symptom_services: (raw.symptom_services ?? []) as Service[],
    uncertainty: raw.uncertainty ?? null,
    data_gaps: raw.data_gaps ?? [],
    considered_changes: (raw.considered_changes ?? []).map((cc) => ({
      change_event_id: cc.change_event_id,
      evidence_id: cc.evidence_id,
      service: cc.service,
      kind: cc.kind,
      at: cc.at,
      verdict: cc.verdict as Verdict,
      reason: cc.reason,
    })),
    hypotheses: (raw.hypotheses ?? []).map(normalizeHypothesis),
    evidence_ids: evidenceItems.map((item) => item.id as EvidenceId),
    coverage: raw.coverage ?? {},
    candidates: raw.candidates,
    llm_calls: raw.llm_calls ?? [],
    hallucinated_dropped: raw.hallucinated_dropped,
  }
}

export async function listAlerts(params?: ListAlertsParams): Promise<Alert[]> {
  if (USE_MOCKS) return mockListAlerts(params)
  const search = new URLSearchParams()
  if (params?.since) search.set('since', params.since)
  if (params?.status) search.set('status', params.status)
  if (params?.limit) search.set('limit', String(params.limit))
  const qs = search.toString()
  const rows = await apiGet<RawAlertOut[]>(`/alerts${qs ? `?${qs}` : ''}`)
  return rows.map(normalizeAlert)
}

export async function postAlert(payload: NewAlert): Promise<PostAlertResponse> {
  if (USE_MOCKS) return mockPostAlert(payload)
  const raw = await apiPost<NewAlert, { alert: RawAlertOut; incident_id: string }>('/alerts', payload)
  return {
    alert: normalizeAlert(raw.alert),
    incident_id: raw.incident_id,
  }
}

export async function getStats(): Promise<InboxStats> {
  if (USE_MOCKS) return mockGetStats()
  return apiGet<InboxStats>('/stats')
}

export async function rerunInvestigation(
  incidentId: string,
  reason?: string,
): Promise<StartInvestigationResponse> {
  if (USE_MOCKS) return mockRerunInvestigation(incidentId)
  return apiPost<{ reason?: string }, StartInvestigationResponse>(
    `/incidents/${encodeURIComponent(incidentId)}/investigations`,
    reason ? { reason } : {},
  )
}

/** What the stored evidence says for the AI's answer and for another suspect, by fixed rules. */
export async function getChallenge(
  investigationId: string,
  service: Service,
  category: FaultCategory,
): Promise<Challenge> {
  if (USE_MOCKS) {
    // Loaded on its own: the made-up incident's results are of no use to the real app.
    const { mockGetChallenge } = await import('@/mocks/challenge')
    return mockGetChallenge(investigationId, service, category)
  }
  const search = new URLSearchParams({ service, category })
  return apiGet<Challenge>(`/investigations/${encodeURIComponent(investigationId)}/challenge?${search.toString()}`)
}

export async function getSecondOpinion(investigationId: string): Promise<SecondOpinion> {
  if (USE_MOCKS) {
    const { mockGetSecondOpinion } = await import('@/mocks/challenge')
    return mockGetSecondOpinion(investigationId)
  }
  return apiGet<SecondOpinion>(`/investigations/${encodeURIComponent(investigationId)}/second-opinion`)
}

export async function listLlmCalls(investigationId: string): Promise<LlmCallsResponse> {
  if (USE_MOCKS) return mockListLlmCalls(investigationId)
  const qs = new URLSearchParams({ investigation_id: investigationId }).toString()
  return apiGet<LlmCallsResponse>(`/llm-calls?${qs}`)
}

export async function getTopology(incidentId: string): Promise<IncidentTopology | null> {
  if (USE_MOCKS) return mockGetTopology(incidentId)
  try {
    return await apiGet<IncidentTopology>(`/incidents/${encodeURIComponent(incidentId)}/topology`)
  } catch (err) {
    if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
      return null
    }
    throw err
  }
}

export async function reviewHypothesis(
  hypothesisId: string,
  payload: HypothesisReviewPayload,
): Promise<HypothesisReviewResponse> {
  if (USE_MOCKS) return mockReviewHypothesis(hypothesisId, payload)
  const raw = await apiPost<HypothesisReviewPayload, { hypothesis: RawHypothesisOut }>(
    `/hypotheses/${encodeURIComponent(hypothesisId)}/review`,
    payload,
  )
  return { hypothesis: normalizeHypothesis(raw.hypothesis) }
}

export async function listActions(incidentId: string): Promise<ActionRecord[] | null> {
  if (USE_MOCKS) return mockListActions(incidentId)
  try {
    return await apiGet<ActionRecord[]>(
      `/incidents/${encodeURIComponent(incidentId)}/actions`,
    )
  } catch (err) {
    if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
      return null
    }
    throw err
  }
}

/** The ack of a queued job: the action in the state it was in when the request was accepted. */
interface QueuedActionResponse {
  job_id: number
  status: string
  action: ActionRecord
}

/** Queues the dry-run (202). The result arrives later, as `action.updated` and a new status. */
export async function dryRunAction(actionId: string): Promise<ActionRecord> {
  if (USE_MOCKS) return mockDryRunAction(actionId)
  const res = await apiPost<Record<string, never>, QueuedActionResponse>(
    `/actions/${encodeURIComponent(actionId)}/dry-run`,
    {},
  )
  return res.action
}

/** Approver only. Sets `approved` and stores the approval token; it does not run anything. */
export async function approveAction(
  actionId: string,
  payload: ApproveActionPayload,
): Promise<ActionRecord> {
  if (USE_MOCKS) return mockApproveAction(actionId, payload)
  const res = await apiPost<ApproveActionPayload, { action: ActionRecord }>(
    `/actions/${encodeURIComponent(actionId)}/approve`,
    payload,
  )
  return res.action
}

/** Approver only. Queues execution of an `approved` action (202); the status becomes `executing`. */
export async function executeAction(actionId: string): Promise<ActionRecord> {
  if (USE_MOCKS) return mockExecuteAction(actionId)
  const res = await apiPost<Record<string, never>, QueuedActionResponse>(
    `/actions/${encodeURIComponent(actionId)}/execute`,
    {},
  )
  return res.action
}

/** Block (proposed, dry_run_done) or cancel (also approved): the reason is required. */
export async function decideAction(
  actionId: string,
  payload: ActionReasonPayload,
): Promise<ActionRecord> {
  if (USE_MOCKS) return mockDecideAction(actionId, payload)
  const res = await apiPost<{ reason: string }, { action: ActionRecord }>(
    `/actions/${encodeURIComponent(actionId)}/${payload.decision}`,
    { reason: payload.reason },
  )
  return res.action
}

// The report the app ships with (lib/evalStatic.ts) while /api/evaluation is a stub; its own chunk, loaded with
// the Evaluation page. Mock mode shows the same one: a made-up score must not look like a result.
export async function getEvalResults(): Promise<EvalResults | null> {
  const { getStaticEvalResults } = await import('@/lib/evalStatic')
  return getStaticEvalResults()
}

/** GET /api/audit: newest first. A 422 (bad since, limit or before_id) is thrown as an ApiError. */
export async function listAuditLog(filters?: AuditLogFilters): Promise<AuditLogEntry[]> {
  if (USE_MOCKS) return mockListAuditLog(filters)
  const search = new URLSearchParams()
  if (filters?.actor) search.set('actor', filters.actor)
  if (filters?.entity) search.set('entity', filters.entity)
  if (filters?.q) search.set('q', filters.q)
  if (filters?.since) search.set('since', filters.since)
  if (filters?.limit !== undefined) search.set('limit', String(filters.limit))
  if (filters?.before_id !== undefined) search.set('before_id', String(filters.before_id))
  const qs = search.toString()
  return apiGet<AuditLogEntry[]>(`/audit${qs ? `?${qs}` : ''}`)
}

/** GET /api/audit/verify: walks the whole log, whatever filters the list uses. */
export async function verifyAuditChain(): Promise<AuditVerifyResult> {
  if (USE_MOCKS) return mockVerifyAuditChain()
  return apiGet<AuditVerifyResult>('/audit/verify')
}

const codePath = (id: string) => `/investigations/${encodeURIComponent(id)}/code`
export async function getCode(id: string) {
  if (USE_MOCKS) return hasCodeSample(id) ? sampleCode : unavailableCode
  return apiGet<CodeResponse>(codePath(id))
}
export async function getCodeFix(id: string) {
  if (USE_MOCKS) return hasCodeSample(id) ? mockFix(id) : null
  try {
    return await apiGet<CodeFixResponse>(codePath(id) + '-fix')
  } catch (error) {
    if (error instanceof ApiError && error.status === 404 && error.code === 'not_found' &&
        error.message === 'no code fix for this investigation') return null
    throw error
  }
}


export async function writeCodeFix(
  ...args:
    [string, 'draft'] | [string, 'approve', ApproveCodeFixRequest] | [string, 'reject', RejectCodeFixRequest]
) {
  if (!USE_MOCKS) {
    const [id, action, body] = args
    if (hasCodeSample(id)) throw Error('Sample investigations require mock mode.')
    const path = codePath(id) + '-fix'
    if (action === 'draft') return apiPost<undefined, CodeFixResponse>(path, undefined)
    if (!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(id)) throw Error('Invalid investigation UUID.')
    if (action === 'approve' && body.draft_hash && body.typed_target)
      return apiPost<ApproveCodeFixRequest, CodeFixResponse>(path + '/approve', body)
    if (action === 'reject' && body.reason.trim())
      return apiPost<RejectCodeFixRequest, CodeFixResponse>(path + '/reject', body)
    throw Error('Invalid review decision.')
  }

  if (!hasCodeSample(args[0])) throw Error('No code sample for this investigation.')
  mockWrite(args[0], args[1], args[2])
}
