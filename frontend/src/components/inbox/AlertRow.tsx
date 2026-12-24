import { Link } from 'react-router'

import { Badge } from '@/components/ui/badge'
import { PLACEMENT_LABELS, alertPlacement } from '@/lib/alertGrouping'
import { alertSeverityLook } from '@/lib/inboxView'
import { SEVERITY_LABELS, isActiveIncident } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import type { Alert, IncidentStatus } from '@/types/api'

interface AlertRowProps {
  alert: Alert
  /** Status of the incident the alert joined; omitted when it joined none or the status is unknown. */
  incidentStatus?: IncidentStatus
  /** The current time in ms: an alert with no incident says "yet" only while an incident could still take it in. */
  now: number
}

export function AlertRow({ alert, incidentStatus, now }: AlertRowProps) {
  const placement = alertPlacement(alert, now)
  // An alert with no incident is live only while an incident could still take it in.
  const active = placement.kind === 'incident' ? isActiveIncident(incidentStatus) : placement.kind === 'waiting'
  const look = alertSeverityLook(alert.severity, active)

  return (
    <li tabIndex={-1} className="flex flex-col gap-1 py-4 focus-visible:outline-2 focus-visible:outline-ring">
      <div className="flex flex-wrap items-center gap-2">
        {look.badge ? (
          <Badge variant="outline" className={look.className}>
            {SEVERITY_LABELS[alert.severity]}
          </Badge>
        ) : (
          <span className={look.className}>{SEVERITY_LABELS[alert.severity]}</span>
        )}
        <span className="min-w-0 text-sm font-bold wrap-anywhere text-foreground">{alert.name}</span>
        <span className="min-w-0 text-[13px] wrap-anywhere text-muted-foreground">
          on <span translate="no">{alert.service ?? 'unknown service'}</span>
        </span>
      </div>

      {alert.summary ? <p className="text-sm wrap-anywhere text-muted-foreground">{alert.summary}</p> : null}

      <div className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
        <span className="text-muted-foreground">{formatIstDateTime(alert.started_at)}</span>
        {placement.kind === 'incident' ? (
          <Link to={`/incidents/${placement.incidentId}`} translate="no" className="font-bold text-link underline underline-offset-4">
            {placement.incidentId}
          </Link>
        ) : (
          <span className="text-muted-foreground">{PLACEMENT_LABELS[placement.kind]}</span>
        )}
      </div>
    </li>
  )
}
