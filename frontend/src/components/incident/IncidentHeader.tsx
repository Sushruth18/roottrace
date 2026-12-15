import { toast } from 'sonner'

import { StepTracker } from '@/components/incident/StepTracker'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { USE_MOCKS } from '@/lib/config'
import { useRerunInvestigation } from '@/lib/queries'
import {
  INCIDENT_STATUS_LABELS,
  INCIDENT_STATUS_STYLES,
  SEVERITY_LABELS,
  SEVERITY_STYLES,
  formatUtcTimestamp,
} from '@/lib/statusStyles'
import type { StreamConnectionState } from '@/lib/useIncidentStream'
import { cn } from '@/lib/utils'
import type { IncidentSummary, Investigation, InvestigationStatus } from '@/types/api'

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
        toast.error(err instanceof Error ? err.message : 'The investigation did not start')
      }
    }
  }

  const alertCount = `${incident.alert_count} ${incident.alert_count === 1 ? 'alert' : 'alerts'}`
  return (
    <header className="mb-4 flex flex-col gap-4">
      <title>{`${incident.id} – RootTrace`}</title>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span translate="no" className="text-[15px] font-bold text-link">
              {incident.id}
            </span>
            <Badge variant="outline" className={SEVERITY_STYLES[incident.severity]}>
              {SEVERITY_LABELS[incident.severity]}
            </Badge>
            <Badge variant="outline" className={INCIDENT_STATUS_STYLES[incident.status]}>
              {INCIDENT_STATUS_LABELS[incident.status]}
            </Badge>
            {!USE_MOCKS && connectionState !== 'idle' ? (
              <span className="inline-flex items-center gap-1 text-[13px] text-ink-muted">
                <span
                  aria-hidden
                  className={cn(
                    'size-1.5 rounded-full',
                    connectionState === 'live' ? 'bg-ink-muted' : 'bg-warning',
                  )}
                />
                {connectionState === 'live' ? 'Live updates' : 'Reconnecting'}
              </span>
            ) : null}
          </div>
          <h1 className="type-h1 max-w-[34ch] wrap-anywhere text-ink">{incident.title}</h1>
          <p className="text-sm wrap-anywhere text-ink-muted">
            {alertCount} since first signal {formatUtcTimestamp(incident.opened_at)}
            {incident.services.length > 0 ? (
              <>
                , across <span translate="no">{incident.services.join(', ')}</span>
              </>
            ) : null}
            .
          </p>
        </div>

        <Button variant="outline" onClick={handleRerun} disabled={rerunMutation.isPending}>
          {rerunMutation.isPending ? 'Starting investigation…' : 'Re-run investigation'}
        </Button>
      </div>

      <StepTracker status={effectiveStatus} />
    </header>
  )
}
