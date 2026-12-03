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
  incident_id: string
  name: string
  service: Service
  severity: AlertSeverity
  status: AlertStatus
  started_at: string
  summary: string
}

export interface EvidenceSummary {
  text: string
  [key: string]: unknown
}

export interface EvidenceItem {
  id: EvidenceId
  investigation_id: string
  type: EvidenceType
  service: Service
  ts_start: string | null
  ts_end: string | null
  summary: EvidenceSummary
  query: string
  source_url: string | null
}

// PROVISIONAL (confirm with MS)
export interface VerifiedCitation extends Citation {
  verification: CitationVerification
}

// PROVISIONAL (confirm with MS)
export interface ConfidenceBreakdown {
  verified_share: number
  scorer_agreement: number
  coverage: number
  model_label: string
  contradiction_penalty: number
}

export interface HypothesisView
  extends Omit<Hypothesis, 'supporting_evidence' | 'contradicting_evidence'> {
  // PROVISIONAL (confirm with MS)
  id: string
  status: HypothesisStatus
  // PROVISIONAL (confirm with MS)
  supporting_evidence: VerifiedCitation[]
  // PROVISIONAL (confirm with MS)
  contradicting_evidence: VerifiedCitation[]
  // PROVISIONAL (confirm with MS)
  confidence_breakdown: ConfidenceBreakdown
  // PROVISIONAL (confirm with MS)
  review_note?: string | null
  // PROVISIONAL (confirm with MS)
  corrected_service?: Service | null
  // PROVISIONAL (confirm with MS)
  corrected_category?: FaultCategory | null
}

export type CoverageStatus = 'available' | 'partial' | 'missing'

export interface ServiceCoverage {
  metrics: CoverageStatus
  logs: CoverageStatus
  traces: CoverageStatus
  events: CoverageStatus
}

export type CoverageMatrix = Record<Service, ServiceCoverage>

// PROVISIONAL (confirm with MS)
export interface CandidatePrior {
  service: Service
  score: number
  onset?: string
}

export interface Investigation {
  id: string
  incident_id: string
  status: InvestigationStatus
  created_at: string
  model: string
  degraded: boolean
  result: InvestigationResult
  hypotheses: HypothesisView[]
  // PROVISIONAL (confirm with MS)
  evidence_ids: EvidenceId[]
  // PROVISIONAL (confirm with MS)
  coverage: CoverageMatrix
  // PROVISIONAL (confirm with MS)
  candidates?: CandidatePrior[]
  // PROVISIONAL (confirm with MS)
  hallucinated_dropped: number
}

export type TopologyNodeRole = 'origin' | 'symptom' | 'healthy' | 'unknown'
export type TopologyAnomaly = 'critical' | 'warning' | 'none'

// PROVISIONAL (confirm with MS)
export interface TopologyNode {
  service: Service
  anomaly: TopologyAnomaly
  role: TopologyNodeRole
}

// PROVISIONAL (confirm with MS)
export interface TopologyEdge {
  from: Service
  to: Service
  error_rate: number | null
  p95: number | null
}

// PROVISIONAL (confirm with MS)
export interface IncidentTopology {
  nodes: TopologyNode[]
  edges: TopologyEdge[]
}

export type ReviewVerdict = 'confirm' | 'correct' | 'reject'

// PROVISIONAL (confirm with MS)
export interface HypothesisReviewPayload {
  verdict: ReviewVerdict
  corrected_service?: Service
  corrected_category?: FaultCategory
  note: string
}

// PROVISIONAL (confirm with MS)
export interface HypothesisReviewResponse {
  hypothesis: HypothesisView
}

// PROVISIONAL (confirm with MS)
export interface IncidentDetail {
  incident: IncidentSummary
  alerts: Alert[]
  latest_investigation: Investigation | null
}

// PROVISIONAL (confirm with MS)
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
  open_incidents: number
  total_incidents: number
  firing_alerts: number
  total_alerts: number
  awaiting_review: number
  gemini_calls_today: number
}
