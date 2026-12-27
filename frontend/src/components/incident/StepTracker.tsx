import { StepRow } from '@/components/street/StepRow'
import { trackerSteps, type TrackerState } from '@/lib/stepTracker'
import type { InvestigationStatus } from '@/types/api'

/** Said to screen readers after a step's name; the current step is announced by aria-current instead. */
const SR_TEXT: Partial<Record<TrackerState, string>> = {
  done: 'done',
  skipped: 'skipped',
  failed: 'failed',
  degraded: 'degraded',
}

/**
 * Where the investigation is, as a stepper. Nothing is drawn between two reports, so the fill moves only when a
 * real step event arrives. Never green: that is for machine-verified things.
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
    <StepRow
      label="Investigation progress"
      lastWidth="76px"
      focus={focus}
      steps={steps.map((step, index) => {
        // The last step names how the run ended when it did not complete; the label already says it.
        const isLast = index === steps.length - 1
        const endLabel = isLast && step.state === 'failed' ? 'Failed' : isLast && step.state === 'degraded' ? 'Degraded' : null
        return { key: step.key, label: endLabel ?? step.label, state: step.state, note: endLabel ? undefined : SR_TEXT[step.state] }
      })}
    />
  )
}
