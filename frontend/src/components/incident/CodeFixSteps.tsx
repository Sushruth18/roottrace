import { CheckIcon, CircleIcon, ClockIcon, XIcon } from 'lucide-react'
import { codeFixSteps, type CorrectionContext } from '@/lib/codeFixSteps'
import { formatIstDateTime } from '@/lib/time'
import { cn } from '@/lib/utils'

const markers = {
  done: { icon: CheckIcon, tone: 'border-link bg-link text-on-cobalt' },
  current: { icon: ClockIcon, tone: 'border-link text-link' },
  failed: { icon: XIcon, tone: 'border-critical text-critical-text bg-critical-tint' },
  waiting: { icon: CircleIcon, tone: 'border-line-strong text-ink-muted' },
}

export function CodeFixSteps({ sample, ...context }: CorrectionContext & { sample?: boolean }) {
  const steps = codeFixSteps(context)
  return (
    <section aria-labelledby="correction-progress" className="min-w-0 space-y-4 wrap-anywhere">
      <div className="flex flex-wrap items-baseline gap-3">
        <h2 id="correction-progress" className="type-street-heading">
          Correction progress
        </h2>
        {sample && <strong className="text-base">Sample data</strong>}
      </div>
      <ol aria-labelledby="correction-progress" className="grid min-w-0 lg:grid-cols-7">
        {steps.map(({ label, state, outcome, detail, at }, i) => {
          const { icon: Icon, tone } = markers[state]
          const connected = state === 'done' && steps[i + 1]?.state === 'done'
          return (
            <li
              key={label}
              aria-current={state === 'current' ? 'step' : undefined}
              className="relative min-w-0 pb-4 pl-11 lg:pr-3 lg:pt-10 lg:pb-0 lg:pl-0"
            >
              {i < steps.length - 1 && (
                <span
                  aria-hidden
                  className={cn(
                    'absolute top-8 bottom-0 left-4 border-l-2 lg:top-4 lg:right-0 lg:bottom-auto lg:left-8 lg:border-t-2 lg:border-l-0',
                    connected ? 'border-link' : 'border-dashed border-line',
                  )}
                />
              )}
              <span
                aria-hidden
                className={cn(
                  'absolute top-0 left-0 flex size-8 items-center justify-center rounded-full border-2',
                  tone,
                )}
              >
                <Icon size={17} strokeWidth={2.5} />
              </span>
              <strong className="block text-lg leading-tight">{label}</strong>
              <span
                className={cn(
                  'mt-1 block text-base font-semibold leading-tight',
                  state === 'failed' && 'text-critical-text',
                  state === 'current' && 'text-link',
                  state === 'waiting' && 'text-ink-muted',
                )}
              >
                {outcome}
              </span>
              <div className="mt-1 text-[14px] leading-snug text-ink-muted">
                {detail && (
                  <span className={i === 0 ? 'font-mono' : ''}>
                    {i === 0 ? 'SHA ' : ''}
                    {detail}
                  </span>
                )}
                {at && (
                  <time className="block" dateTime={at}>
                    {formatIstDateTime(at)}
                  </time>
                )}
                {!at && state !== 'waiting' && i !== 0 && <span className="block">Time — Waiting</span>}
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
