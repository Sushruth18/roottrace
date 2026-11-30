/**
 * Frontend domain types. Source of truth is contracts/schemas/ (TG + MS);
 * replace these hand-written types with generated ones when the schemas land.
 */

export type Service = 'gateway' | 'auth' | 'catalog' | 'order' | 'payment' | 'inventory' | 'postgres'

export type IncidentStatus = 'open' | 'investigating' | 'awaiting_review' | 'remediating' | 'closed'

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

export const WORKSPACE_TABS = ['diagnosis', 'signals', 'timeline', 'actions'] as const
export type WorkspaceTab = (typeof WORKSPACE_TABS)[number]

export interface IncidentSummary {
  id: string
  title: string
  status: IncidentStatus
  opened_at: string
  alert_count: number
  services: Service[]
}
