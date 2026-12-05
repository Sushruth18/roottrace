import { Link } from 'react-router'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { Alert, AlertSeverity } from '@/types/api'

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

export function AlertRow({ alert }: { alert: Alert }) {
  return (
    <li className="flex flex-col gap-2 rounded-lg border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Badge variant="outline" className={cn('capitalize', SEVERITY_STYLES[alert.severity])}>
            {alert.severity}
          </Badge>
          <span className="font-mono text-sm font-medium text-foreground">{alert.name}</span>
        </div>
        <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
          {alert.service ?? '—'}
        </Badge>
      </div>

      <p className="text-xs text-muted-foreground">{alert.summary || '—'}</p>

      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="font-mono text-muted-foreground">
          {formatUtcTimestamp(alert.started_at)}
        </span>
        {alert.incident_id ? (
          <Link
            to={`/incidents/${alert.incident_id}`}
            className="font-mono text-primary hover:underline"
          >
            {alert.incident_id}
          </Link>
        ) : (
          <span className="font-mono text-muted-foreground">Unassigned</span>
        )}
      </div>
    </li>
  )
}
