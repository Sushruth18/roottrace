import { useNavigate } from 'react-router'

import { Badge } from '@/components/ui/badge'
import { TableCell, TableRow } from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { AlertSeverity, IncidentStatus, IncidentSummary } from '@/types/api'

const STATUS_STYLES: Record<IncidentStatus, string> = {
  open: 'border-critical/50 bg-critical/10 text-critical',
  investigating: 'border-ai/50 bg-ai/10 text-ai',
  awaiting_review: 'border-warning/50 bg-warning/10 text-warning',
  remediating: 'border-primary/50 bg-primary/10 text-primary',
  closed: 'border-border text-muted-foreground',
}

const STATUS_LABELS: Record<IncidentStatus, string> = {
  open: 'Open',
  investigating: 'Investigating',
  awaiting_review: 'Awaiting review',
  remediating: 'Remediating',
  closed: 'Closed',
}

const SEVERITY_STYLES: Record<AlertSeverity, string> = {
  critical: 'border-critical/50 bg-critical/10 text-critical',
  warning: 'border-warning/50 bg-warning/10 text-warning',
  info: 'border-border text-muted-foreground',
}

function formatUtcTimestamp(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

export function IncidentRow({ incident }: { incident: IncidentSummary }) {
  const navigate = useNavigate()
  const openIncident = () => navigate(`/incidents/${incident.id}`)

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
      className="cursor-pointer focus-visible:bg-surface-raised focus-visible:outline-none"
    >
      <TableCell className="whitespace-normal">
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <span className="font-mono text-xs text-primary">{incident.id}</span>
            <span className="font-medium text-foreground">{incident.title}</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {incident.services.map((service) => (
              <Badge key={service} variant="outline" className="font-mono text-xs text-muted-foreground">
                {service}
              </Badge>
            ))}
          </div>
        </div>
      </TableCell>
      <TableCell>
        <Badge variant="outline" className={cn('capitalize', SEVERITY_STYLES[incident.severity])}>
          {incident.severity}
        </Badge>
      </TableCell>
      <TableCell>
        <Badge variant="outline" className={STATUS_STYLES[incident.status]}>
          {STATUS_LABELS[incident.status]}
        </Badge>
      </TableCell>
      <TableCell className="font-mono text-xs text-foreground">{incident.alert_count}</TableCell>
      <TableCell className="font-mono text-xs text-muted-foreground">
        {formatUtcTimestamp(incident.opened_at)}
      </TableCell>
    </TableRow>
  )
}
