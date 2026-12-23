import { Link, useNavigate } from 'react-router'

import { Badge } from '@/components/ui/badge'
import { formatIstDateTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import { TableCell, TableRow } from '@/components/ui/table'
import { isPlainRowClick } from '@/lib/rowClick'
import {
  INCIDENT_STATUS_LABELS,
  INCIDENT_STATUS_STYLES,
  SEVERITY_LABELS,
  SEVERITY_STYLES,
  isActiveIncident,
} from '@/lib/statusStyles'
import type { IncidentSummary } from '@/types/api'

export function IncidentRow({ incident }: { incident: IncidentSummary }) {
  const navigate = useNavigate()
  const href = `/incidents/${incident.id}`
  const active = isActiveIncident(incident.status)

  return (
    <TableRow
      // A mouse shortcut for the link below; keyboard and new-tab gestures go through the link.
      onClick={(event) => {
        if (isPlainRowClick(event)) navigate(href)
      }}
      className="cursor-pointer has-[a:focus-visible]:bg-tile-2"
    >
      <TableCell className="whitespace-normal">
        <div className="flex flex-col gap-1 py-1 max-md:min-w-60">
          <Link to={href} className="flex flex-wrap items-baseline gap-2">
            <span translate="no" className="text-[13px] text-primary">
              {incident.id}
            </span>
            <span
              className={cn(
                'min-w-0 wrap-anywhere',
                active ? 'font-bold text-foreground' : 'font-normal text-muted-foreground',
              )}
            >
              {incident.title}
            </span>
          </Link>
          {incident.services.length > 0 ? (
            <span translate="no" className="text-[13px] wrap-anywhere text-muted-foreground">
              {incident.services.join(', ')}
            </span>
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
          <TableCell className="text-[13px] text-muted-foreground">
            {SEVERITY_LABELS[incident.severity]}
          </TableCell>
          <TableCell className="text-[13px] text-muted-foreground">
            {INCIDENT_STATUS_LABELS[incident.status]}
          </TableCell>
        </>
      )}
      <TableCell className="text-sm text-foreground">{incident.alert_count}</TableCell>
      <TableCell className="text-[13px] text-muted-foreground">
        {formatIstDateTime(incident.opened_at)}
      </TableCell>
    </TableRow>
  )
}
