/**
 * Presentation-only class maps shared by several components (see frontend/DESIGN.md).
 * Hypothesis status lines live in lib/trustLine.ts.
 */
import type { ActionStatus, AlertSeverity, IncidentStatus, Risk } from '@/types/api'

const CRITICAL_BADGE = 'border-transparent bg-critical-tint text-critical-text'
const WARNING_BADGE = 'border-transparent bg-warning-tint text-warning-text'
const NEUTRAL_BADGE = 'border-line-strong text-ink-muted'

export const SEVERITY_STYLES: Record<AlertSeverity, string> = {
  critical: CRITICAL_BADGE,
  warning: WARNING_BADGE,
  info: NEUTRAL_BADGE,
}

export const SEVERITY_LABELS: Record<AlertSeverity, string> = {
  critical: 'Critical',
  warning: 'Warning',
  info: 'Info',
}

export const INCIDENT_STATUS_STYLES: Record<IncidentStatus, string> = {
  open: CRITICAL_BADGE,
  investigating: 'border-dashed border-line-strong text-ink',
  diagnosed: WARNING_BADGE,
  mitigating: 'border-link text-link',
  resolved: NEUTRAL_BADGE,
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

/** Action status; healthy only once telemetry confirmed recovery after a human approval. */
export const ACTION_STATUS_STYLES: Record<ActionStatus, string> = {
  proposed: WARNING_BADGE,
  dry_run_done: 'border-link text-link',
  approved: 'border-link text-link',
  executing: 'border-link text-link',
  executed: 'border-link text-link',
  // Green is the border only: it is never used for text.
  verified: 'border-healthy text-ink',
  blocked: CRITICAL_BADGE,
  failed: CRITICAL_BADGE,
  verification_failed: CRITICAL_BADGE,
  cancelled: NEUTRAL_BADGE,
}

export const RISK_STYLES: Record<Risk, string> = {
  low: 'border-line-strong text-ink',
  medium: WARNING_BADGE,
  high: CRITICAL_BADGE,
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
