import { useId, type MouseEvent } from 'react'
import { CheckIcon } from 'lucide-react'
import { toast } from 'sonner'

import { StepTracker } from '@/components/incident/StepTracker'
import { Label } from '@/components/street/Label'
import { SEVERITY_BAND_TONE, STATUS_BAND_TONE } from '@/components/street/labelTones'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { useRerunInvestigation } from '@/lib/queries'
import { INCIDENT_STATUS_LABELS, SEVERITY_LABELS } from '@/lib/statusStyles'
import { pageTitle } from '@/lib/pageTitle'
import type { StreamConnectionState } from '@/lib/useIncidentStream'
import { formatIstDateTime, formatIstTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import { plural } from '@/lib/words'
import type { IncidentSummary, Investigation, InvestigationStatus } from '@/types/api'

interface IncidentHeaderProps {
  incident: IncidentSummary
  investigation: Investigation | null
  liveStepStatus: InvestigationStatus | null
  /** The step a failed run stopped at, when the stream reported one. */
  failedAt?: InvestigationStatus | null
  /** The open tab has steps of its own (an action's): with the run finished, only those are shown. */
  tabHasSteps?: boolean
  connectionState: StreamConnectionState
  /** A run is queued or running: the backend refuses a re-run until it ends (409 investigation_running). */
  runInProgress?: boolean
  /** When the backend verified a fix, if it has. */
  fixVerifiedAt?: string | null
  onOpenActions?: () => void
}

export function IncidentHeader({
  incident,
  investigation,
  liveStepStatus,
  failedAt = null,
  tabHasSteps = false,
  connectionState,
  runInProgress = false,
  fixVerifiedAt = null,
  onOpenActions,
}: IncidentHeaderProps) {
  const rerunMutation = useRerunInvestigation(incident.id)
  const rerunReasonId = useId()
  const effectiveStatus = liveStepStatus ?? investigation?.status
  const finished = !runInProgress && ['done', 'degraded', 'failed'].includes(effectiveStatus ?? '')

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

  // A real link, so it can open in a new tab; a plain click switches tabs in place.
  const openActions = (event: MouseEvent) => {
    if (!onOpenActions || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return
    event.preventDefault()
    onOpenActions()
  }

  // What the run shown read: said here, so it holds for every tab.
  const isReplay = !runInProgress && investigation?.mode === 'bundle'
  const capturedAt = formatIstDateTime(investigation?.telemetry?.captured_at, '')
  return (
    <header className="flex flex-col pt-3">
      <title>{pageTitle(incident.id)}</title>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3.5">
        <div className="flex min-h-11.5 flex-wrap items-center gap-2.5">
          <span translate="no" className="font-mono text-[17px] font-medium">
            {incident.id}
          </span>
          <Label tone={SEVERITY_BAND_TONE[incident.severity]}>{SEVERITY_LABELS[incident.severity]}</Label>
          <Label tone={STATUS_BAND_TONE[incident.status]}>{INCIDENT_STATUS_LABELS[incident.status]}</Label>
          {connectionState === 'live' || connectionState === 'reconnecting' ? (
            <span className="inline-flex items-center gap-1.5 text-[14px]">
              <span
                aria-hidden
                className={cn('size-2 rounded-full', connectionState === 'live' ? 'bg-current' : 'bg-warning')}
              />
              {connectionState === 'live' ? 'Live updates' : 'Reconnecting'}
            </span>
          ) : null}
        </div>

        <div className="flex flex-col items-end gap-1.5 max-[600px]:items-start">
          <Button
            variant="line"
            size="street"
            onClick={handleRerun}
            disabled={rerunMutation.isPending || runInProgress}
            aria-describedby={runInProgress ? rerunReasonId : undefined}
            className="disabled:border-2 disabled:border-current disabled:text-inherit"
          >
            {rerunMutation.isPending ? 'Starting investigation…' : 'Re-run investigation'}
          </Button>
          {runInProgress ? (
            <p id={rerunReasonId} className="text-[14px]">
              A run is in progress. Re-run is available when it ends.
            </p>
          ) : null}
        </div>
      </div>
      <h1 className="type-street-incident mt-1 max-[600px]:mt-4 wrap-anywhere">{incident.title}</h1>
      {/* On every tab. Always there, so a fix verified while the page is open is announced. */}
      <div aria-live="polite">
        {fixVerifiedAt ? (
          <a
            href="?tab=actions"
            onClick={openActions}
            data-fix-verified=""
            className="mt-3.5 inline-flex items-center gap-2 rounded-chip border-3 border-healthy px-3 py-1 text-[17px] font-extrabold text-ink underline decoration-2 underline-offset-4 hover:bg-current/10"
          >
            <CheckIcon aria-hidden="true" className="size-5 shrink-0 text-healthy" strokeWidth={3.5} />
            Fix verified at {formatIstTime(fixVerifiedAt)}
          </a>
        ) : null}
      </div>
      <p className="mt-3 text-[17px] leading-normal wrap-anywhere">
        {plural(incident.alert_count, 'alert')} since first signal {formatIstDateTime(incident.opened_at)}.
        {isReplay ? (
          <span data-replay="">
            {' '}
            {capturedAt ? `Replay of telemetry captured at ${capturedAt}.` : 'Replay of captured telemetry.'}
          </span>
        ) : null}
      </p>

      {tabHasSteps && finished ? null : (
        <div className="mt-6.5">
          <StepTracker status={effectiveStatus} failedAt={failedAt} />
        </div>
      )}
    </header>
  )
}
