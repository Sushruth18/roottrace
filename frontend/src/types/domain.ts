import type {
  FaultCategory as GeneratedFaultCategory,
  Service as GeneratedService,
} from '@/types/investigation.gen'

/**
 * Frontend domain types reconciled with generated contract types
 * (contracts/schemas/ via investigation.gen.ts) and backend/app/core/domain.py.
 */

export type Service = GeneratedService

export const SERVICES: readonly Service[] = [
  'gateway',
  'auth',
  'catalog',
  'order',
  'payment',
  'inventory',
  'postgres',
] as const

export const FAULT_CATEGORIES: readonly GeneratedFaultCategory[] = [
  'deployment_regression',
  'config_error',
  'memory_exhaustion',
  'cpu_saturation',
  'network_latency',
  'dependency_unavailable',
  'database_connectivity',
  'database_slow_query',
  'pod_failure',
  'no_clear_fault',
  'unknown',
] as const

export type IncidentStatus = 'open' | 'investigating' | 'diagnosed' | 'mitigating' | 'resolved'

export type InvestigationStatus =
  | 'queued'
  | 'collecting'
  | 'scoring'
  | 'gemini'
  | 'verifying'
  | 'done'
  | 'degraded'
  | 'failed'

export type CitationVerification = 'verified' | 'unverified' | 'hallucinated' | 'contradicted'

export type AlertSeverity = 'critical' | 'warning' | 'info'

export type AlertStatus = 'firing' | 'resolved'

export type ActionStatus =
  | 'proposed'
  | 'dry_run_done'
  | 'approved'
  | 'blocked'
  | 'cancelled'
  | 'executing'
  | 'executed'
  | 'failed'
  | 'verified'
  | 'verification_failed'

export type ApprovalDecision = 'approve' | 'block' | 'cancel'

export type AuditActor = 'user' | 'system' | 'gemini' | 'executor'

export const AUDIT_ACTORS: readonly AuditActor[] = [
  'user',
  'system',
  'gemini',
  'executor',
] as const

export const EVIDENCE_TYPES = [
  'metric',
  'log_cluster',
  'trace',
  'k8s_event',
  'change',
  'version_split',
] as const

/** Set by the backend only; the UI maps it to a colour (UI_RULES.md), never computes it. */
export type HypothesisStatus =
  | 'proposed'
  | 'evidence_verified'
  | 'unsupported'
  | 'human_confirmed'
  | 'human_rejected'
  | 'human_corrected'
  | 'confirmed_by_remediation'
  | 'remediation_inconclusive'

export const WORKSPACE_TABS = ['diagnosis', 'signals', 'timeline', 'actions', 'challenge', 'code-fix'] as const
export type WorkspaceTab = (typeof WORKSPACE_TABS)[number]

export interface IncidentSummary {
  id: string
  title: string
  status: IncidentStatus
  severity: AlertSeverity
  first_alert_at?: string | null
  opened_at: string
  window_start?: string | null
  window_end?: string | null
  alert_count: number
  services: Service[]
}
