import { Link } from 'react-router'

import { Badge } from '@/components/ui/badge'
import {
  SEVERITY_LABELS,
  SEVERITY_STYLES,
  formatUtcTimestamp,
  isActiveIncident,
} from '@/lib/statusStyles'
import type { Alert, IncidentStatus } from '@/types/api'

/** incidentStatus: status of the incident the alert joined; omitted when ungrouped or unknown. */
export function AlertRow({
  alert,
  incidentStatus,
}: {
  alert: Alert
  incidentStatus?: IncidentStatus
}) {
  return (
    <li className="flex flex-col gap-1 py-4 first:pt-0">
      <div className="flex flex-wrap items-center gap-2">
        {isActiveIncident(incidentStatus) ? (
          <Badge variant="outline" className={SEVERITY_STYLES[alert.severity]}>
            {SEVERITY_LABELS[alert.severity]}
          </Badge>
        ) : (
          <span className="text-xs text-muted-foreground">{SEVERITY_LABELS[alert.severity]}</span>
        )}
        <span className="min-w-0 text-sm font-bold wrap-anywhere text-foreground">{alert.name}</span>
        <span className="min-w-0 text-xs wrap-anywhere text-muted-foreground">
          on <span translate="no">{alert.service ?? 'unknown service'}</span>
        </span>
      </div>

      {alert.summary ? <p className="text-sm wrap-anywhere text-muted-foreground">{alert.summary}</p> : null}

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="text-muted-foreground">{formatUtcTimestamp(alert.started_at)}</span>
        {alert.incident_id ? (
          <Link
            to={`/incidents/${alert.incident_id}`}
            translate="no"
            className="text-primary hover:underline"
          >
            {alert.incident_id}
          </Link>
        ) : (
          <span className="text-muted-foreground">Not grouped yet</span>
        )}
      </div>
    </li>
  )
}
