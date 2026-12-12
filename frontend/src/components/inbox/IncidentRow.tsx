import { useNavigate } from 'react-router'

import { Badge } from '@/components/ui/badge'
import { TableCell, TableRow } from '@/components/ui/table'
import {
  INCIDENT_STATUS_LABELS,
  INCIDENT_STATUS_STYLES,
  SEVERITY_LABELS,
  SEVERITY_STYLES,
  formatUtcTimestamp,
  isActiveIncident,
} from '@/lib/statusStyles'
import type { IncidentSummary } from '@/types/api'

export function IncidentRow({ incident }: { incident: IncidentSummary }) {
  const navigate = useNavigate()
  const openIncident = () => navigate(`/incidents/${incident.id}`)
  const active = isActiveIncident(incident.status)

  return (
    <TableRow
      tabIndex={0}
      role="link"
      onClick={openIncident}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          openIncident()
        }
      }}
      className="cursor-pointer focus-visible:bg-panel focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <TableCell className="whitespace-normal">
        <div className="flex flex-col gap-1 py-1">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="text-xs text-primary">{incident.id}</span>
            <span className="font-bold text-foreground">{incident.title}</span>
          </div>
          {incident.services.length > 0 ? (
            <span className="text-xs text-muted-foreground">{incident.services.join(', ')}</span>
          ) : null}
        </div>
      </TableCell>
      {active ? (
        <>
          <TableCell>
            <Badge variant="outline" className={SEVERITY_STYLES[incident.severity]}>
              {SEVERITY_LABELS[incident.severity]}
            </Badge>
          </TableCell>
          <TableCell>
            <Badge variant="outline" className={INCIDENT_STATUS_STYLES[incident.status]}>
              {INCIDENT_STATUS_LABELS[incident.status]}
            </Badge>
          </TableCell>
        </>
      ) : (
        <>
          <TableCell className="text-xs text-muted-foreground">
            {SEVERITY_LABELS[incident.severity]}
          </TableCell>
          <TableCell className="text-xs text-muted-foreground">
            {INCIDENT_STATUS_LABELS[incident.status]}
          </TableCell>
        </>
      )}
      <TableCell className="text-sm text-foreground">{incident.alert_count}</TableCell>
      <TableCell className="text-xs text-muted-foreground">
        {formatUtcTimestamp(incident.opened_at)}
      </TableCell>
    </TableRow>
  )
}
