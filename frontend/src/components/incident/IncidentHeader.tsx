import { useId } from 'react'
import { toast } from 'sonner'

import { StepTracker } from '@/components/incident/StepTracker'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { useRerunInvestigation } from '@/lib/queries'
import {
  INCIDENT_STATUS_LABELS,
  INCIDENT_STATUS_STYLES,
  SEVERITY_LABELS,
  SEVERITY_STYLES,
} from '@/lib/statusStyles'
import { pageTitle } from '@/lib/pageTitle'
import type { StreamConnectionState } from '@/lib/useIncidentStream'
import { formatIstDateTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { IncidentSummary, Investigation, InvestigationStatus } from '@/types/api'

interface IncidentHeaderProps {
  incident: IncidentSummary
  investigation: Investigation | null
  liveStepStatus: InvestigationStatus | null
  /** The step a failed run stopped at, when the stream reported one. */
  failedAt?: InvestigationStatus | null
  connectionState: StreamConnectionState
  /** A run is queued or running: the backend refuses a re-run until it ends (409 investigation_running). */
  runInProgress?: boolean
}

export function IncidentHeader({
  incident,
  investigation,
  liveStepStatus,
  failedAt = null,
  connectionState,
  runInProgress = false,
}: IncidentHeaderProps) {
  const rerunMutation = useRerunInvestigation(incident.id)
  const rerunReasonId = useId()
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
      <title>{pageTitle(incident.id)}</title>
      <div className="flex flex-wrap items-start justify-between gap-4">
        {/* Takes the room up to the button; the button drops below it only when less than 20rem is left. */}
        <div className="flex min-w-0 grow basis-80 flex-col gap-2.5">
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
            {connectionState === 'live' || connectionState === 'reconnecting' ? (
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
          <h1 className="type-h1 wrap-anywhere text-ink">{incident.title}</h1>
          <p className="text-sm wrap-anywhere text-ink-muted">
            {alertCount} since first signal {formatIstDateTime(incident.opened_at)}
            {incident.services.length > 0 ? (
              <>
                , across <span translate="no">{incident.services.join(', ')}</span>
              </>
            ) : null}
            .
          </p>
        </div>

        <div className="flex max-w-64 flex-col items-end gap-1.5">
          <Button
            variant="outline"
            onClick={handleRerun}
            disabled={rerunMutation.isPending || runInProgress}
            aria-describedby={runInProgress ? rerunReasonId : undefined}
          >
            {rerunMutation.isPending ? 'Starting investigation…' : 'Re-run investigation'}
          </Button>
          {runInProgress ? (
            <p id={rerunReasonId} className="text-right text-[13px] text-ink-muted">
              A run is in progress. Re-run is available when it ends.
            </p>
          ) : null}
        </div>
      </div>

      <StepTracker status={effectiveStatus} failedAt={failedAt} />
    </header>
  )
}
