import type { CSSProperties } from 'react'
import { MinusIcon, XIcon } from 'lucide-react'

import { cn } from '@/lib/utils'

export type StepState = 'done' | 'current' | 'waiting' | 'skipped' | 'failed' | 'degraded'

export interface Step {
  key: string
  label: string
  state: StepState
  /** Said to screen readers after the label. */
  note?: string
  /** The step things stand at. Without it, the one that is `current`. */
  here?: boolean
}

/**
 * The line into a step: solid once the step has been reached, dashed where it was skipped or ended without a
 * result. A failed step is reached only if the step before it finished; when the failure is only known as the
 * end, nothing fills.
 */
function lineInto(state: StepState, previous: StepState | undefined): 'filled' | 'dashed' | 'empty' {
  if (state === 'done' || state === 'current') return 'filled'
  if (state === 'failed') return previous === 'done' ? 'filled' : 'empty'
  if (state === 'skipped' || state === 'degraded') return 'dashed'
  return 'empty'
}

const DOT: Record<StepState, string> = {
  done: 'border-link bg-link',
  current: 'border-link bg-link',
  waiting: 'border-line-strong bg-(--band)',
  skipped: 'border-line-strong bg-(--band) text-ink-muted',
  failed: 'border-critical bg-critical text-tile',
  degraded: 'border-warning bg-warning',
}

const LABEL: Record<StepState, string> = {
  done: 'font-semibold text-ink',
  current: 'font-extrabold text-ink',
  waiting: 'text-ink-muted',
  skipped: 'text-ink-muted',
  failed: 'font-extrabold text-critical-text',
  degraded: 'font-extrabold text-ink',
}

/**
 * Steps on one line. Every step and every line segment is whole: filled when the backend has reported that
 * step, empty when it has not, so the fill moves only when a real change arrives. Never green.
 */
export function StepRow({
  label,
  steps,
  lastWidth,
  focus,
}: {
  label: string
  steps: readonly Step[]
  /** Room for the last step's label; the others share the rest. */
  lastWidth: string
  /** The one step whose label shows on a phone, when they do not all fit. */
  focus?: number
}) {
  return (
    <ol
      aria-label={label}
      className="step-tracker"
      style={{ '--last': lastWidth, '--gaps': steps.length - 1 } as CSSProperties}
    >
      {steps.map((step, index) => {
        const line = lineInto(step.state, steps[index - 1]?.state)
        return (
          <li
            key={step.key}
            data-state={step.state}
            aria-current={(step.here ?? step.state === 'current') ? 'step' : undefined}
            className="relative flex flex-col items-start gap-2 text-[15px]"
          >
            {/* From the dot before to this one. */}
            {index > 0 ? (
              <span
                aria-hidden
                data-line={line}
                className={cn(
                  'step-line overflow-hidden',
                  line === 'dashed' ? 'h-0 border-t-4 border-dashed border-line-strong' : 'h-1.25 bg-current/20',
                )}
              >
                <span
                  className={cn(
                    'absolute inset-0 origin-left bg-link motion-safe:transition-transform motion-safe:duration-300 motion-safe:ease-(--rt-ease-out)',
                    line === 'filled' ? 'scale-x-100' : 'scale-x-0',
                  )}
                />
              </span>
            ) : null}
            <span
              aria-hidden
              data-dot
              className={cn(
                'relative z-10 grid size-4.25 shrink-0 place-items-center rounded-full border-2',
                DOT[step.state],
              )}
            >
              {step.state === 'failed' ? <XIcon className="size-3" strokeWidth={3.5} /> : null}
              {step.state === 'skipped' ? <MinusIcon className="size-2.5" strokeWidth={3.5} /> : null}
              {step.state === 'current' ? (
                <span className="absolute -inset-1.5 rounded-full border-2 border-link motion-safe:animate-pulse" />
              ) : null}
            </span>
            <span className="whitespace-nowrap">
              <span
                data-label
                className={cn(LABEL[step.state], focus !== undefined && index !== focus && 'max-md:sr-only')}
              >
                {step.label}
              </span>{' '}
              {step.note ? <span className="sr-only">{step.note}</span> : null}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
