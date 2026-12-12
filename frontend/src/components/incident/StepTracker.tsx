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
    <ol aria-label="Investigation progress" className="flex flex-wrap items-center gap-2">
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

        const circleClass = isFailed
          ? 'border-critical text-critical'
          : isDegraded
            ? 'border-warning text-warning'
            : isDone
              ? 'border-primary bg-primary text-primary-foreground'
              : isCurrent
                ? 'border-2 border-primary text-foreground'
                : 'border-rule text-muted-foreground'

        const textClass = isFailed
          ? 'text-critical'
          : isDegraded
            ? 'text-warning'
            : isDone || isCurrent
              ? 'text-foreground'
              : 'text-muted-foreground'

        return (
          <li key={step.key} aria-current={isCurrent ? 'step' : undefined} className="flex items-center gap-2 text-sm">
            <span
              className={cn(
                'flex size-6 items-center justify-center rounded-full border text-xs',
                circleClass,
              )}
            >
              {index + 1}
            </span>
            <span className={textClass}>{label}</span>
            {index < PIPELINE_STEPS.length - 1 ? (
              <span
                aria-hidden
                className={cn('h-px w-4', isDone ? 'bg-primary' : 'bg-border')}
              />
            ) : null}
          </li>
        )
      })}
    </ol>
  )
}
