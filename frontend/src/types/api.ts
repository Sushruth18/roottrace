import type {
  ActionId,
  Citation,
  Confidence,
  ConsideredChange,
  EvidenceRequest,
  FaultCategory,
  Hypothesis,
  InvestigationResult,
  ProposedAction,
  Risk,
  Tool,
  Verdict,
} from '@/types/investigation.gen'
import type {
  AlertSeverity,
  AlertStatus,
  CitationVerification,
  HypothesisStatus,
  IncidentStatus,
  IncidentSummary,
  InvestigationStatus,
  Service,
} from '@/types/domain'

export type {
  ActionId,
  AlertSeverity,
  AlertStatus,
  Citation,
  CitationVerification,
  Confidence,
  ConsideredChange,
  EvidenceRequest,
  FaultCategory,
  Hypothesis,
  HypothesisStatus,
  IncidentStatus,
  IncidentSummary,
  InvestigationResult,
  InvestigationStatus,
  ProposedAction,
  Risk,
  Service,
  Tool,
  Verdict,
}

export type EvidenceType =
  | 'metric'
  | 'log_cluster'
  | 'trace'
  | 'k8s_event'
  | 'change'
  | 'version_split'

export type EvidenceId = `E-${'M' | 'L' | 'T' | 'K' | 'C' | 'V'}-${string}`

export interface Alert {
  id: string
  incident_id: string | null
  name: string
  service: Service | null
  severity: AlertSeverity
  status: AlertStatus
  started_at: string
  summary: string
}

export interface EvidenceSummary {
  text?: string
  [key: string]: unknown
}

export interface EvidenceItem {
  id: EvidenceId
  investigation_id: string
  type: EvidenceType
  service: Service | null
  ts_start: string | null
  ts_end: string | null
  summary: EvidenceSummary
  query: string
  source_url: string | null
  verification?: CitationVerification | null
}

export interface VerifiedCitation extends Citation {
  verification: CitationVerification
}

export interface ConfidenceBreakdown {
  verified_share: number
  scorer_agreement: number
  coverage: number
  model_label: string
  contradiction_penalty: number
}

export interface HypothesisView {
  id: string
  rank: number
  suspected_service: Service
  fault_category: FaultCategory
  mechanism: string
  causality_note: string | null
  confirm_by: string | null
  status: HypothesisStatus
  confidence: Confidence
  confidence_score?: number | null
  confidence_breakdown: ConfidenceBreakdown | null
  missing_evidence: string[]
  supporting_evidence: VerifiedCitation[]
  contradicting_evidence: VerifiedCitation[]
  related_change_ids?: string[]
  review_note?: string | null
  corrected_service?: Service | null
  corrected_category?: FaultCategory | null
}

export type CoverageStatus = 'available' | 'partial' | 'missing'

export interface ServiceCoverage {
  metrics: CoverageStatus
  logs: CoverageStatus
  traces: CoverageStatus
  events: CoverageStatus
}

export type CoverageMatrix = Partial<Record<Service, ServiceCoverage>>

export interface CandidatePrior {
  service: Service
  score: number
  onset?: string
}

export interface ConsideredChangeView {
  change_event_id?: string
  evidence_id: string | null
  service?: string | null
  kind?: string
  at?: string
  verdict: Verdict
  reason: string
}

export interface LlmCall {
  id: string
  purpose: string
  model: string
  attempt: number
  status: string
  http_code: number | null
  latency_ms: number | null
  input_tokens: number | null
  output_tokens: number | null
  thinking_tokens: number | null
  est_cost_usd: number | null
  pack_bytes: number
  created_at: string
}

export interface LlmCallTotals {
  calls: number
  input_tokens: number
  output_tokens: number
  thinking_tokens: number
  est_cost_usd: number | null
}

export interface LlmCallsResponse {
  llm_calls: LlmCall[]
  totals: LlmCallTotals
}

export interface InvestigationSummary {
  id: string
  status: InvestigationStatus
  mode: string | null
  started_at: string | null
  finished_at: string | null
}

export interface Investigation {
  id: string
  incident_id: string
  status: InvestigationStatus
  mode: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string | null
  error: string | null
  model: string | null
  degraded: boolean
  summary: string | null
  symptom_services: Service[]
  uncertainty: string | null
  data_gaps: string[]
  considered_changes: ConsideredChangeView[]
  hypotheses: HypothesisView[]
  evidence_ids: EvidenceId[]
  coverage: CoverageMatrix
  candidates?: CandidatePrior[]
  llm_calls: LlmCall[]
  hallucinated_dropped: number | null
}

export interface IncidentDetail {
  incident: IncidentSummary
  alerts: Alert[]
  latest_investigation: InvestigationSummary | null
}

export interface StartInvestigationResponse {
  investigation_id: string
  status: 'queued'
}

export interface NewAlert {
  name: string
  service: Service
  severity: AlertSeverity
  description: string
  starts_at?: string
}

export interface PostAlertResponse {
  alert: Alert
  incident_id: string
}

export interface ListAlertsParams {
  since?: string
  status?: AlertStatus
}

export interface InboxStats {
  alerts_last_hour: number
  incidents_last_hour: number
  open_incidents: number
  noise_reduction: number | null
}

export type TopologyNodeRole = 'origin' | 'symptom' | 'healthy' | 'unknown'
export type TopologyAnomaly = 'critical' | 'warning' | 'none'

// PROVISIONAL (confirm with MS — endpoint not yet implemented on backend)
export interface TopologyNode {
  service: Service
  anomaly: TopologyAnomaly
  role: TopologyNodeRole
}

// PROVISIONAL (confirm with MS — endpoint not yet implemented on backend)
export interface TopologyEdge {
  from: Service
  to: Service
  error_rate: number | null
  p95: number | null
}

// PROVISIONAL (confirm with MS — endpoint not yet implemented on backend)
export interface IncidentTopology {
  nodes: TopologyNode[]
  edges: TopologyEdge[]
}

export type ReviewVerdict = 'confirm' | 'correct' | 'reject'

// PROVISIONAL (confirm with MS — endpoint not yet implemented on backend)
export interface HypothesisReviewPayload {
  verdict: ReviewVerdict
  corrected_service?: Service
  corrected_category?: FaultCategory
  note: string
}

// PROVISIONAL (confirm with MS — endpoint not yet implemented on backend)
export interface HypothesisReviewResponse {
  hypothesis: HypothesisView
}
