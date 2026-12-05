import { RotateCwIcon } from 'lucide-react'
import { toast } from 'sonner'

import { StepTracker } from '@/components/incident/StepTracker'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { USE_MOCKS } from '@/lib/config'
import { useRerunInvestigation } from '@/lib/queries'
import type { StreamConnectionState } from '@/lib/useIncidentStream'
import { cn } from '@/lib/utils'
import type {
  AlertSeverity,
  IncidentStatus,
  IncidentSummary,
  Investigation,
  InvestigationStatus,
} from '@/types/api'

const STATUS_STYLES: Record<IncidentStatus, string> = {
  open: 'border-critical/50 bg-critical/10 text-critical',
  investigating: 'border-ai/50 bg-ai/10 text-ai',
  diagnosed: 'border-warning/50 bg-warning/10 text-warning',
  mitigating: 'border-primary/50 bg-primary/10 text-primary',
  resolved: 'border-border text-muted-foreground',
}

const STATUS_LABELS: Record<IncidentStatus, string> = {
  open: 'Open',
  investigating: 'Investigating',
  diagnosed: 'Diagnosed',
  mitigating: 'Mitigating',
  resolved: 'Resolved',
}

const SEVERITY_STYLES: Record<AlertSeverity, string> = {
  critical: 'border-critical/50 bg-critical/10 text-critical',
  warning: 'border-warning/50 bg-warning/10 text-warning',
  info: 'border-border text-muted-foreground',
}

function formatUtcTimestamp(iso: string): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

interface IncidentHeaderProps {
  incident: IncidentSummary
  investigation: Investigation | null
  liveStepStatus: InvestigationStatus | null
  connectionState: StreamConnectionState
}

export function IncidentHeader({
  incident,
  investigation,
  liveStepStatus,
  connectionState,
}: IncidentHeaderProps) {
  const rerunMutation = useRerunInvestigation(incident.id)
  const effectiveStatus = liveStepStatus ?? investigation?.status

  const handleRerun = async () => {
    try {
      const res = await rerunMutation.mutateAsync(undefined)
      toast.success(`Investigation ${res.investigation_id} queued for ${incident.id}`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        toast.info(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : 'Failed to start investigation')
      }
    }
  }

  return (
    <header className="mb-6 flex flex-col gap-4 border-b pb-6">
      <title>{`${incident.id} · RootTrace`}</title>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-medium text-primary">{incident.id}</span>
            <Badge
              variant="outline"
              className={cn('capitalize', SEVERITY_STYLES[incident.severity])}
            >
              {incident.severity}
            </Badge>
            <Badge variant="outline" className={STATUS_STYLES[incident.status]}>
              {STATUS_LABELS[incident.status]}
            </Badge>
            {!USE_MOCKS && connectionState !== 'idle' ? (
              <Badge
                variant="outline"
                className={cn(
                  'font-mono text-xs',
                  connectionState === 'live'
                    ? 'border-primary/50 text-primary'
                    : 'border-warning/50 text-warning',
                )}
              >
                {connectionState === 'live' ? 'Live' : 'Reconnecting'}
              </Badge>
            ) : null}
          </div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{incident.title}</h1>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="font-mono">
              first signal {formatUtcTimestamp(incident.opened_at)}
            </span>
            <span aria-hidden>·</span>
            <span className="font-mono">{incident.alert_count} alerts</span>
            <span aria-hidden>·</span>
            <div className="flex flex-wrap gap-2">
              {incident.services.map((svc) => (
                <Badge key={svc} variant="outline" className="font-mono text-xs text-muted-foreground">
                  {svc}
                </Badge>
              ))}
            </div>
          </div>
        </div>

        <Button
          variant="outline"
          onClick={handleRerun}
          disabled={rerunMutation.isPending}
        >
          <RotateCwIcon className={cn(rerunMutation.isPending && 'animate-spin')} />
          {rerunMutation.isPending ? 'Starting...' : 'Re-run investigation'}
        </Button>
      </div>

      <StepTracker status={effectiveStatus} />
    </header>
  )
}
