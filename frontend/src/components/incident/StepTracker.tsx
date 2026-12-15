import { cn } from '@/lib/utils'
import type { InvestigationStatus } from '@/types/api'

const PIPELINE_STEPS: { key: InvestigationStatus; label: string }[] = [
  { key: 'queued', label: 'Queued' },
  { key: 'collecting', label: 'Collecting' },
  { key: 'scoring', label: 'Scoring' },
  { key: 'gemini', label: 'Gemini' },
  { key: 'verifying', label: 'Verifying' },
  { key: 'done', label: 'Complete' },
]

function getActiveStepIndex(status?: InvestigationStatus): number {
  if (!status) return -1
  if (status === 'done' || status === 'degraded' || status === 'failed') {
    return PIPELINE_STEPS.length - 1
  }
  return PIPELINE_STEPS.findIndex((step) => step.key === status)
}

export function StepTracker({ status }: { status?: InvestigationStatus }) {
  const activeIndex = getActiveStepIndex(status)

  return (
    <ol aria-label="Investigation progress" className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {PIPELINE_STEPS.map((step, index) => {
        const isTerminal = index === PIPELINE_STEPS.length - 1
        const isDone = activeIndex > index || (isTerminal && status === 'done')
        const isCurrent = activeIndex === index && !isDone
        const isDegraded = isTerminal && status === 'degraded'
        const isFailed = isTerminal && status === 'failed'

        const label = isDegraded
          ? 'Degraded'
          : isFailed
            ? 'Failed'
            : step.label

        // Dots: filled when done, cobalt now, an empty ring still to come.
        const dotClass = isFailed
          ? 'border-critical bg-critical'
          : isDegraded
            ? 'border-warning bg-warning'
            : isDone
              ? 'border-ink-muted bg-ink-muted'
              : isCurrent
                ? 'border-link bg-link'
                : 'border-line-strong'

        const textClass = isFailed
          ? 'text-critical-text'
          : isDegraded
            ? 'text-warning-text'
            : isCurrent
              ? 'font-bold text-ink'
              : 'text-ink-muted'

        return (
          <li
            key={step.key}
            aria-current={isCurrent ? 'step' : undefined}
            className="flex items-center gap-2 text-sm"
          >
            <span aria-hidden className={cn('size-2.5 rounded-full border-2', dotClass)} />
            <span className={textClass}>{label}</span>
            {isDone ? <span className="sr-only">done</span> : null}
          </li>
        )
      })}
    </ol>
  )
}
