import { SEVERITY_STYLES, isActiveIncident } from '@/lib/statusStyles'
import type { AlertSeverity, IncidentSummary } from '@/types/api'

/** Unresolved incidents first, resolved ones after. Inside each group the order the server sent (newest first) is kept. */
export function sortIncidents(incidents: readonly IncidentSummary[]): IncidentSummary[] {
  const rank = (i: IncidentSummary) => (isActiveIncident(i.status) ? 0 : 1)
  return incidents
    .map((incident, index) => ({ incident, index }))
    .sort((a, b) => rank(a.incident) - rank(b.incident) || a.index - b.index)
    .map(({ incident }) => incident)
}

/**
 * The look of an alert's severity in the feed. Critical is always a badge, so it is never weaker than a warning;
 * a warning is a badge only while its incident is active, and info is always plain text.
 */
export function alertSeverityLook(
  severity: AlertSeverity,
  incidentActive: boolean,
): { badge: boolean; className: string } {
  if (severity === 'critical' || (severity === 'warning' && incidentActive)) {
    return { badge: true, className: SEVERITY_STYLES[severity] }
  }
  return { badge: false, className: 'text-[13px] text-muted-foreground' }
}
