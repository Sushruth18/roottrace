import { AlertTriangleIcon, XIcon } from 'lucide-react'

import {
  elapsedMs,
  formatElapsed,
  stepRows,
  waitingSeconds,
  type RunState,
  type StepRow,
} from '@/lib/investigationRun'
import { useNow } from '@/lib/useNow'
import type { StreamConnectionState } from '@/lib/useIncidentStream'
import { cn } from '@/lib/utils'

/** What the backend said about a step, in words. Nothing is added to it. */
function noteFor(step: StepRow['step'], run: RunState): string | null {
  if (step === 'collecting' && run.telemetry) {
    return run.telemetry === 'bundle' ? 'replay of captured telemetry' : `from ${run.telemetry} sources`
  }
  if (step === 'gemini' && run.evidenceCount !== null) {
    return `${run.evidenceCount} evidence ${run.evidenceCount === 1 ? 'item' : 'items'} sent`
  }
  return null
}

const DOT: Record<StepRow['state'], string> = {
  done: 'border-ink-muted bg-ink-muted',
  current: 'border-link bg-link',
  waiting: 'border-line-strong',
  skipped: 'border-line-strong',
  failed: 'border-critical bg-critical',
}

const STATE_WORD: Record<StepRow['state'], string> = {
  done: 'done',
  current: 'in progress',
  waiting: 'waiting',
  skipped: 'not reached',
  failed: 'failed',
}

export function StepList({ run }: { run: RunState }) {
  const rows = stepRows(run)
  return (
    <ol aria-label="Investigation steps" className="flex flex-col gap-2.5">
      {rows.map((row) => {
        const note = noteFor(row.step, run)
        return (
          <li
            key={row.step}
            data-state={row.state}
            aria-current={row.state === 'current' ? 'step' : undefined}
            className="flex items-center gap-3 text-[15px]"
          >
            <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full border-2', DOT[row.state])} />
            <span
              className={cn(
                row.state === 'current' ? 'font-bold text-ink' : 'text-ink-muted',
                row.state === 'failed' && 'font-bold text-critical-text',
              )}
            >
              {row.label}
            </span>
            {note ? <span className="text-sm text-ink-muted">{note}</span> : null}
            <span className="sr-only">{STATE_WORD[row.state]}</span>
          </li>
        )
      })}
    </ol>
  )
}

/**
 * Holds the answer's slot while a run is in progress (DESIGN.md, Investigating tile). It shows the
 * steps the backend has reported and how long the run has taken, and nothing it cannot know.
 */
export function InvestigatingTile({
  run,
  connectionState = 'idle',
  pollingMs = 0,
  replacesAnswer = false,
  className,
}: {
  run: RunState
  connectionState?: StreamConnectionState
  /** Set while the event stream is down and the page is asking for the latest state instead. */
  pollingMs?: number
  /** A re-run: an earlier answer exists but is not shown. */
  replacesAnswer?: boolean
  className?: string
}) {
  const now = useNow(run.investigationId !== null && run.outcome === null)
  const elapsed = elapsedMs(run, now)
  const waiting = waitingSeconds(run, now)
  const lost = connectionState === 'reconnecting'

  return (
    <section
      aria-label="Investigation in progress"
      className={cn(
        'flex h-full flex-col gap-4 rounded-tile border-2 border-dashed border-line-strong bg-tile p-8',
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="rounded-chip border-2 border-line-strong px-2.5 text-[13px] leading-[22px] font-bold text-ink-muted">
          Not ready
        </span>
        {elapsed !== null ? (
          <span className="text-[13px] text-ink-muted">
            Running for <span className="font-bold text-ink tabular-nums">{formatElapsed(elapsed)}</span>
          </span>
        ) : null}
      </div>
      <h3 className="text-[40px] leading-none font-[780] tracking-[-0.03em] text-ink font-stretch-[118%]">
        Investigating
      </h3>

      <StepList run={run} />

      <div className="flex flex-col gap-1.5 text-sm text-ink-muted" role="status">
        {lost ? (
          <p>
            <b className="text-ink">Live updates lost.</b>{' '}
            {pollingMs > 0
              ? `Checking for the latest step every ${Math.round(pollingMs / 1000)} s instead.`
              : 'Reconnecting.'}
          </p>
        ) : null}
        {waiting !== null ? (
          <p>
            <b className="text-ink">Still waiting for the next step.</b> The last one changed{' '}
            {waiting} s ago.
          </p>
        ) : null}
        {replacesAnswer ? <p>The previous answer is not shown while this run is in progress.</p> : null}
      </div>

      <p className="mt-auto text-sm text-ink-muted">Nothing here is a finding yet.</p>
    </section>
  )
}

/** Where a failed or degraded run ended up: its real state and the backend's reason, no verdict. */
export function RunEndedTile({
  outcome,
  reason,
  run,
  className,
}: {
  outcome: 'failed' | 'degraded'
  reason: string | null
  /** Null when the steps of this run are not known (it ended before this page was opened). */
  run: RunState | null
  className?: string
}) {
  const failed = outcome === 'failed'
  const Icon = failed ? XIcon : AlertTriangleIcon
  return (
    <section
      aria-label={failed ? 'Investigation failed' : 'Investigation degraded'}
      className={cn(
        'flex h-full flex-col gap-4 rounded-tile border-2 border-dashed bg-tile p-8',
        failed ? 'border-critical' : 'border-warning',
        className,
      )}
    >
      <span
        className={cn(
          'self-start rounded-chip border-2 px-2.5 text-[13px] leading-[22px] font-bold',
          failed ? 'border-critical text-critical-text' : 'border-warning text-warning-text',
        )}
      >
        No answer
      </span>
      <h3 className="flex items-center gap-3 text-[32px] leading-none font-[780] tracking-[-0.03em] text-ink font-stretch-[118%]">
        <Icon aria-hidden className={cn('size-7', failed ? 'text-critical' : 'text-warning')} />
        {failed ? 'Investigation failed' : 'Ended without a model answer'}
      </h3>
      <p className="max-w-prose text-[15px] wrap-anywhere text-ink">
        {reason ? (
          <>
            <span className="text-ink-muted">Reason reported: </span>
            {reason}
          </>
        ) : (
          'The backend did not give a reason.'
        )}
      </p>
      {run ? <StepList run={run} /> : null}
      <p className="mt-auto text-sm text-ink-muted">
        {failed
          ? 'Nothing here is a finding. Use Re-run investigation to try again.'
          : 'Nothing here is a finding.'}
      </p>
    </section>
  )
}
