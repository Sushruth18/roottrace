import { MinusIcon, XIcon } from 'lucide-react'

import { trackerSteps, type TrackerState } from '@/lib/stepTracker'
import { cn } from '@/lib/utils'
import type { InvestigationStatus } from '@/types/api'

/** Said to screen readers after a step's name; the current step is announced by aria-current instead. */
const SR_TEXT: Partial<Record<TrackerState, string>> = {
  done: 'done',
  skipped: 'skipped',
  failed: 'failed',
  degraded: 'degraded',
}

/**
 * The line into a step: solid once the run has reached it, dashed where a step was skipped. A failed step
 * is reached only if the step before it finished; when the failure is only known as the end, nothing fills.
 */
function lineInto(state: TrackerState, previous: TrackerState | undefined): 'filled' | 'dashed' | 'empty' {
  if (state === 'done' || state === 'current') return 'filled'
  if (state === 'failed') return previous === 'done' ? 'filled' : 'empty'
  if (state === 'skipped' || state === 'degraded') return 'dashed'
  return 'empty'
}

const DOT: Record<TrackerState, string> = {
  done: 'border-link bg-link',
  current: 'border-link bg-link',
  waiting: 'border-line-strong bg-transparent',
  skipped: 'border-line-strong bg-transparent text-ink-muted',
  failed: 'border-critical bg-critical text-tile',
  degraded: 'border-warning bg-warning',
}

const LABEL: Record<TrackerState, string> = {
  done: 'text-ink-muted',
  current: 'font-bold text-ink',
  waiting: 'text-ink-muted',
  skipped: 'text-ink-muted',
  failed: 'font-bold text-critical-text',
  degraded: 'font-bold text-warning-text',
}

/**
 * Where the investigation is, as a stepper. Every step and every line segment is whole: filled when the
 * backend has reported that step, empty when it has not. Nothing is drawn between two reports, so the fill
 * moves only when a real step event arrives. Never green: that is for machine-verified things.
 */
export function StepTracker({
  status,
  failedAt,
}: {
  status?: InvestigationStatus
  /** The step a failed run stopped at, when the backend reported one. */
  failedAt?: InvestigationStatus | null
}) {
  const steps = trackerSteps(status, failedAt)
  // Below 768px only one label fits: the step in focus. A run that has ended shows how it ended.
  const ended = steps.every((s) => s.state === 'done' || s.state === 'skipped' || s.state === 'degraded')
  const focus = ended ? steps.length - 1 : Math.max(0, steps.findIndex((s) => s.state === 'current' || s.state === 'failed'))

  return (
    <ol aria-label="Investigation progress" className="flex w-full items-center">
      {steps.map((step, index) => {
        const line = lineInto(step.state, steps[index - 1]?.state)
        // The last step names how the run ended when it did not complete; the label already says it.
        const isLast = index === steps.length - 1
        const endLabel = isLast && step.state === 'failed' ? 'Failed' : isLast && step.state === 'degraded' ? 'Degraded' : null
        return (
          <li
            key={step.key}
            data-state={step.state}
            aria-current={step.state === 'current' ? 'step' : undefined}
            className={cn(
              'flex items-center text-sm',
              // Never narrower than its own content; on a phone the step with the label is only as wide as it.
              index > 0 && 'min-w-fit flex-1',
              index === focus && 'max-md:flex-none',
            )}
          >
            {index > 0 ? (
              <span
                aria-hidden
                data-line={line}
                className={cn(
                  'relative mx-1.5 h-0 min-w-4 flex-1 overflow-hidden md:mx-2',
                  line === 'dashed' ? 'border-t-2 border-dashed border-line-strong' : 'h-0.5 rounded-full bg-line',
                )}
              >
                <span
                  className={cn(
                    'absolute inset-0 origin-left rounded-full bg-link motion-safe:transition-transform motion-safe:duration-300 motion-safe:ease-(--rt-ease-out)',
                    line === 'filled' ? 'scale-x-100' : 'scale-x-0',
                  )}
                />
              </span>
            ) : null}
            <span className="relative flex shrink-0 items-center gap-2">
              <span
                aria-hidden
                data-dot
                className={cn(
                  'relative grid shrink-0 place-items-center rounded-full border-2',
                  step.state === 'failed' || step.state === 'degraded' || step.state === 'skipped' ? 'size-4' : 'size-3',
                  DOT[step.state],
                )}
              >
                {step.state === 'failed' ? <XIcon className="size-3" strokeWidth={3.5} /> : null}
                {step.state === 'skipped' ? <MinusIcon className="size-2.5" strokeWidth={3.5} /> : null}
                {step.state === 'current' ? (
                  <span className="absolute -inset-1.5 rounded-full border-2 border-link motion-safe:animate-pulse" />
                ) : null}
              </span>
              <span data-label className={cn(LABEL[step.state], index !== focus && 'max-md:sr-only')}>
                {endLabel ?? step.label}
              </span>
              {SR_TEXT[step.state] && !endLabel ? <span className="sr-only">{SR_TEXT[step.state]}</span> : null}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
