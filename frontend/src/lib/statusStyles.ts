/**
 * Presentation-only class maps shared by several components (see UI_RULES.md).
 * Badges are outlines on the ground colour: no tinted fills, because critical
 * text on a tint or on a panel falls below WCAG AA.
 */
import type { ActionStatus, AlertSeverity, HypothesisStatus, IncidentStatus } from '@/types/api'

export const SEVERITY_STYLES: Record<AlertSeverity, string> = {
  critical: 'border-critical text-critical',
  warning: 'border-warning text-warning',
  info: 'border-rule text-muted-foreground',
}

export const SEVERITY_LABELS: Record<AlertSeverity, string> = {
  critical: 'Critical',
  warning: 'Warning',
  info: 'Info',
}

export const INCIDENT_STATUS_STYLES: Record<IncidentStatus, string> = {
  open: 'border-critical text-critical',
  investigating: 'border-dashed border-ink-muted text-foreground',
  diagnosed: 'border-warning text-warning',
  mitigating: 'border-primary text-primary',
  resolved: 'border-rule text-muted-foreground',
}

/** Only active incidents get coloured severity and status; resolved ones are plain muted text. */
export function isActiveIncident(status: IncidentStatus | null | undefined): boolean {
  return status !== 'resolved'
}

export const INCIDENT_STATUS_LABELS: Record<IncidentStatus, string> = {
  open: 'Open',
  investigating: 'Investigating',
  diagnosed: 'Diagnosed',
  mitigating: 'Mitigating',
  resolved: 'Resolved',
}

/**
 * AI status is shown by line style, not colour: the line hardens as trust grows.
 * Text stays ink; healthy green is reserved for confirmed-by-remediation.
 */
export const HYPOTHESIS_STATUS_LINES: Record<HypothesisStatus, string> = {
  proposed: 'border border-dashed border-ink-muted',
  evidence_verified: 'border border-solid border-ink-muted',
  unsupported: 'border border-dashed border-warning',
  human_confirmed: 'border-2 border-solid border-ink',
  human_rejected: 'border border-solid border-rule',
  human_corrected: 'border border-solid border-rule',
  confirmed_by_remediation: 'border border-solid border-healthy',
  remediation_inconclusive: 'border border-dashed border-warning',
}

export const HYPOTHESIS_STATUS_TEXT: Record<HypothesisStatus, string> = {
  proposed: 'text-foreground',
  evidence_verified: 'text-foreground',
  unsupported: 'text-foreground',
  human_confirmed: 'text-foreground',
  human_rejected: 'text-muted-foreground',
  human_corrected: 'text-muted-foreground',
  confirmed_by_remediation: 'text-foreground',
  remediation_inconclusive: 'text-foreground',
}

export const HYPOTHESIS_STATUS_LABELS: Record<HypothesisStatus, string> = {
  proposed: 'Proposed',
  evidence_verified: 'Evidence-verified',
  unsupported: 'Unsupported',
  human_confirmed: 'Human-confirmed',
  human_rejected: 'Human-rejected',
  human_corrected: 'Human-corrected',
  confirmed_by_remediation: 'Confirmed-by-remediation',
  remediation_inconclusive: 'Remediation-inconclusive',
}

/** Action status; healthy only once telemetry confirmed recovery after a human approval. */
export const ACTION_STATUS_STYLES: Record<ActionStatus, string> = {
  proposed: 'border-warning text-warning',
  dry_run_done: 'border-primary text-primary',
  approved: 'border-primary text-primary',
  executing: 'border-primary text-primary',
  executed: 'border-primary text-primary',
  verified: 'border-healthy text-healthy',
  blocked: 'border-critical text-critical',
  failed: 'border-critical text-critical',
  verification_failed: 'border-critical text-critical',
  cancelled: 'border-rule text-muted-foreground',
}

/** What approving an action does, for button labels: "Approve rollback". */
const ACTION_NOUNS: Record<string, string> = {
  rollback_deployment: 'rollback',
  restart_deployment: 'restart',
  scale_deployment: 'scaling',
  revert_configmap: 'config revert',
}

export function actionNoun(actionId: string): string {
  return ACTION_NOUNS[actionId] ?? humanize(actionId)
}

/** "config error" → "Config error". */
export function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** "deployment_regression" → "deployment regression", for enum values shown as text. */
export function humanize(value: string): string {
  return value.replaceAll('_', ' ')
}

/** "2026-12-05T14:27:40Z" → "2026-12-05 14:27:40Z". */
export function formatUtcTimestamp(iso: string | null | undefined, empty = '—'): string {
  if (!iso) return empty
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}
