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
  ActionStatus,
  AlertSeverity,
  AlertStatus,
  ApprovalDecision,
  AuditActor,
  CitationVerification,
  HypothesisStatus,
  IncidentStatus,
  IncidentSummary,
  InvestigationStatus,
  Service,
} from '@/types/domain'

export type {
  ActionId,
  ActionStatus,
  AlertSeverity,
  AlertStatus,
  ApprovalDecision,
  AuditActor,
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
  /** When the backend received it: what alert grouping goes by. */
  received_at: string
  /** Set once the alert has resolved. */
  ends_at: string | null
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

export interface HypothesisReviewInfo {
  verdict: ReviewVerdict
  corrected_service: Service | null
  corrected_category: FaultCategory | null
  note: string | null
  user: { id: string; name: string }
  at: string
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
  allowed_verdicts?: ReviewVerdict[]
  review?: HypothesisReviewInfo | null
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

/** Where a run read its telemetry. captured_at is when a replay's telemetry was captured; null for a live run. */
export interface TelemetryInfo {
  source: 'live' | 'bundle'
  bundle_run_id: string | null
  captured_at: string | null
  window_start: string | null
  window_end: string | null
}

export interface InvestigationSummary {
  id: string
  status: InvestigationStatus
  degraded_reason?: string | null
  mode: string | null
  started_at: string | null
  finished_at: string | null
}

export interface Investigation {
  id: string
  incident_id: string
  status: InvestigationStatus
  mode: string | null
  telemetry?: TelemetryInfo | null
  started_at: string | null
  finished_at: string | null
  created_at: string | null
  error: string | null
  model: string | null
  degraded: boolean
  degraded_reason?: string | null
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
  /** Newest first, 100 unless asked, 500 at most. */
  limit?: number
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

export interface HypothesisReviewResponse {
  hypothesis: HypothesisView
}

export interface ApprovalOut {
  id: string
  action_id: string
  user_id: string
  decision: ApprovalDecision
  reason: string | null
  typed_target: string | null
  action_hash: string | null
  nonce: string | null
  expires_at: string | null
  created_at: string
}

/** What the executor reports (actions.result). Absent for block and cancel. */
export interface ActionResult {
  configmap_restored?: boolean | null
  restart_confirmed?: boolean | null
  needs_inspection?: boolean
  reconciled?: boolean
  outcome: string
  code?: string | null
  reason?: string | null
  replayed?: boolean
  duration_s?: number | null
  from_revision?: number | null
  to_revision?: number | null
  new_revision?: number | null
  new_replicaset?: string | null
}

export type VerificationOutcome = 'verified' | 'not_verified' | 'unknown'

export interface VerificationProblem {
  kind?: string
  text: string
  value?: number | null
  metric?: string
  service?: string
}

export interface VerificationSample {
  at: string
  service: string
  err_ratio: number | null
  p95_s: number | null
  alerts: string[] | null
}

export interface VerificationCheck {
  at: string
  healthy: boolean
  problems: VerificationProblem[]
  pods_ready?: number | null
  pods_wanted?: number | null
}

/** actions.verification: updated after every check; outcome stays null while it runs. */
export interface ActionVerification {
  outcome: VerificationOutcome | null
  reason?: string | null
  next_step?: string | null
  started_at?: string | null
  deadline_at?: string | null
  finished_at?: string | null
  next_check_at?: string | null
  healthy_since?: string | null
  interval_s?: number | null
  stable_s?: number | null
  timeout_s?: number | null
  thresholds?: { error_ratio?: number; p95_s?: number } | null
  samples?: VerificationSample[]
  checks?: VerificationCheck[]
  blockers?: VerificationProblem[]
  hypothesis_status?: string | null
}

export interface ConfigMapKeyChange {
  key: string
  current_value: string
  restored_value: string
}

export interface ActionRecord {
  configmap?: string | null
  namespace?: string | null
  id: string
  incident_id: string
  hypothesis_id: string | null
  investigation_id: string | null
  action_id: Exclude<ActionId, 'none'>
  target: Service
  params: Record<string, unknown>
  status: ActionStatus
  risk: Risk
  rationale: string | null
  expected_effect: string | null
  dry_run_diff: Record<string, unknown> | null
  action_hash: string | null
  latest_approval?: ApprovalOut | null
  result?: ActionResult | null
  verification?: ActionVerification | null
  executed_at?: string | null
  verified_at?: string | null
  created_at: string
  /** Read-only, worked out by the server on every read: may it still be approved or run? Missing on an older backend. */
  still_allowed?: boolean
  /** Why not, in one sentence. Set only when `still_allowed` is false. */
  not_allowed_reason?: string | null
  /** Set while the action is open and a newer run ended without a supported answer. It stops nothing. */
  newer_run_note?: string | null
}

export interface ApproveActionPayload {
  typed_target: string
  reason: string
}

export interface ActionReasonPayload {
  decision: 'block' | 'cancel'
  reason: string
}

export interface EvalCount {
  correct: number
  total: number
}

export interface EvalSplits {
  test: EvalCount
  dev: EvalCount
  all: EvalCount
}

export interface EvalStats {
  mean: number
  median: number
  max: number
  n: number
}

export interface EvalCitationGrades {
  sampled: number
  graded: number
  supports: number
  partly: number
  does_not_support: number
}

export interface EvalSystemSummary {
  system: string
  models: string[]
  top1: EvalSplits
  service_top1: EvalSplits
  top3: EvalSplits
  /** The control measures are null for a system they do not apply to. */
  false_positives: {
    count: number
    total: number
    unanswered: number
  } | null
  no_cause_correct: EvalCount | null
  coincidental_ok: EvalCount | null
  citations: {
    verified_system: boolean
    cited: number
    invented: number
    shown_invented: number | null
    dropped_anywhere: number | null
  }
  tokens: {
    input: EvalStats | null
    output: EvalStats | null
    thinking: EvalStats | null
  }
  cost_usd: {
    stats: EvalStats | null
    total: number | null
    unknown: number
  }
  latency_s: EvalStats | null
  api: {
    calls: number
    failed_calls: number
    retries: number
    blocked: number
    injected: number
    degraded: number
    failed_runs: number
    not_run_quota: number
    missing: number
  }
}

export type EvalRunSplit = 'dev' | 'test' | 'control' | 'unscored'
export type EvalRunKind = 'fault' | 'no_cause' | 'coincidental' | 'unscored'
export type EvalRunStatus = 'answered' | 'degraded' | 'failed' | 'not_run_quota' | 'missing'

export interface EvalRun {
  run_id: string
  system: string
  repetition: number
  split: EvalRunSplit
  kind: EvalRunKind
  status: EvalRunStatus
  model: string | null
  answer: {
    service: string
    category: string
    level: Confidence
  } | null
  truth: {
    service: string | null
    categories: string[]
    harmless: string[]
  } | null
  rule_based: string | null
  correct_top1: boolean | null
  in_top3: boolean | null
  control_correct: boolean | null
  false_positive: boolean | null
  coincidental_ok: boolean | null
  cited: number
  invented: number
  tokens_input: number | null
  tokens_output: number | null
  cost_usd: number | null
  latency_s: number | null
  reason: string | null
}

export type EvalFailureKind =
  | 'miss'
  | 'false_positive'
  | 'harmless_change'
  | 'degraded'
  | 'failed'
  | 'not_run'
  | 'missing'
  | 'unscored'
  | 'invented_citation'
  | 'unsupported_citation'

export interface EvalFailure {
  run_id: string
  system: string
  repetition: number
  split: EvalRunSplit
  kind: EvalFailureKind
  detail: string
  answer: string
  truth: string
}

export interface EvalResults {
  version: 1
  eval_id: string
  generated_at: string
  git_sha: string
  git_dirty: boolean
  k: number
  /** Answers per run of each system; absent when k holds for all. A system without a model gives one. */
  answers_per_run?: Record<string, number>
  /** The version of the rules of each system without a model. */
  rules?: Record<string, string>
  b1_token_cap: number
  prompts: Record<string, { version: string; sha256: string }>
  summary: EvalSystemSummary[]
  citation_grades: EvalCitationGrades | null
  runs: EvalRun[]
  failures: EvalFailure[]
  excluded: string[]
  unscored: string[]
  b1_limitation: string
  threats: string[]
}

export interface EvidenceFilters {
  type?: EvidenceType
  service?: Service
}

export interface AuditLogEntry {
  id: number
  at: string
  actor: AuditActor
  event: string
  entity: string
  entity_id: string
  payload: Record<string, unknown>
  prev_hash: string | null
  hash: string
  actor_user_id: string | null
}

/** Query of GET /api/audit (backend/app/api/audit.py). Rows come newest first; before_id pages backwards. */
export interface AuditLogFilters {
  actor?: string
  entity?: string
  q?: string
  since?: string
  limit?: number
  before_id?: number
}

/** GET /api/audit/verify: the whole log is walked; checked_entries includes the broken entry. */
export interface AuditVerifyResult {
  valid: boolean
  checked_entries: number
  broken_at_id: number | null
}

/** GET /investigations/{id}/challenge (backend/app/challenge/schemas.py). Fixed rules, no AI. */
export type SignState = 'found' | 'not_seen' | 'speaks_against' | 'no_data'
export type ChallengeOutcome = 'answer_better' | 'challenger_better' | 'equal' | 'cannot_compare'

export interface ChallengeSign {
  key: string
  /** The sign we would expect. */
  text: string
  /** Why this cause would leave it. */
  why: string
  state: SignState
  /** What the stored evidence shows, or what is missing. */
  detail: string
  evidence_ids: EvidenceId[]
}

export interface ChallengeSuspect {
  service: Service
  category: FaultCategory
  /** Empty for the category `unknown`: it expects nothing. */
  signs: ChallengeSign[]
  found: number
  not_seen: number
  speaks_against: number
  no_data: number
}

/** Rank 1 as the AI gave it; a review does not change it. */
export interface ChallengeAnswer extends ChallengeSuspect {
  hypothesis_id: string
  status: HypothesisStatus
}

export interface Challenge {
  investigation_id: string
  /** Null: the investigation has no AI answer. */
  answer: ChallengeAnswer | null
  challenger: ChallengeSuspect
  comparison: { outcome: ChallengeOutcome; text: string }
}

/** GET /investigations/{id}/second-opinion: every other suspect by the same rules. Advice only. */
export type SecondOpinionStatus = 'agrees' | 'disagrees' | 'cannot_compare' | 'no_ai_answer'

export interface SecondOpinionRival {
  /** Null: "no clear fault", which is about the whole shop. */
  service: Service | null
  category: FaultCategory
  found: number
  total_signs: number
  text: string
}

export interface SecondOpinion {
  investigation_id: string
  status: SecondOpinionStatus
  compared: number
  equal: number
  rivals: SecondOpinionRival[]
}
