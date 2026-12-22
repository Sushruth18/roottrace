import { AlertTriangleIcon, CheckIcon, CircleIcon, XIcon } from 'lucide-react'
import type { ReactNode, Ref } from 'react'

import { ScrollBox } from '@/components/layout/ScrollBox'
import { FieldLabel } from '@/components/layout/Section'
import {
  actionPhase,
  countdown,
  formatClock,
  healthyFor,
  latestSamples,
  verificationSilentSince,
  type ActionPhase,
} from '@/lib/actionState'
import { PHASE_LABELS, formatUtcTimestamp } from '@/lib/statusStyles'
import { useNow } from '@/lib/useNow'
import { cn } from '@/lib/utils'
import type { ActionRecord } from '@/types/api'

const STEPS = ['Approved', 'Executing', 'Executed', 'Verifying', 'Outcome'] as const
type StepState = 'done' | 'current' | 'pending' | 'stopped'

/** Where each phase stands on the five steps. It reads the backend's status and nothing else. */
function stepStates(phase: ActionPhase): StepState[] | null {
  switch (phase) {
    case 'approved':
      return ['current', 'pending', 'pending', 'pending', 'pending']
    case 'executing':
      return ['done', 'current', 'pending', 'pending', 'pending']
    case 'verifying':
      return ['done', 'done', 'done', 'current', 'pending']
    case 'verified':
    case 'not_verified':
    case 'unknown':
      return ['done', 'done', 'done', 'done', 'current']
    case 'failed':
      return ['done', 'stopped', 'pending', 'pending', 'pending']
    default:
      return null
  }
}

/** One line per phase for the live region. It changes with the status, not with the clock. */
const ANNOUNCEMENT: Partial<Record<ActionPhase, string>> = {
  approved: 'Approved. Waiting for execution to start.',
  executing: 'Executing. The executor is applying the change.',
  verifying: 'Verifying. Checking that the services recovered.',
  verified: 'Confirmed by remediation.',
  not_verified: 'Not verified. Recovery was not confirmed.',
  unknown: 'Unknown. Recovery could not be checked.',
  failed: 'Execution failed.',
}

const percent = (ratio: number) => `${Number((ratio * 100).toFixed(1))}%`
const seconds = (s: number) => `${Number(s.toFixed(3))} s`

function StepIcon({ state }: { state: StepState }) {
  if (state === 'done') return <CheckIcon aria-hidden="true" className="size-4" />
  if (state === 'stopped') return <XIcon aria-hidden="true" className="size-4 text-critical" />
  return (
    <CircleIcon
      aria-hidden="true"
      className={cn('size-4', state === 'current' && 'fill-cobalt text-cobalt')}
    />
  )
}

function Value({ over, children }: { over: boolean; children: ReactNode }) {
  return over ? (
    <span className="inline-flex items-center gap-1 font-bold text-warning-text">
      <AlertTriangleIcon aria-hidden="true" className="size-3.5" />
      {children}
      <span className="sr-only"> over the limit</span>
    </span>
  ) : (
    <span>{children}</span>
  )
}

/** Verification as it runs: time left, how long it has held, and each service against its limits. */
function VerifyingDetails({ action }: { action: ActionRecord }) {
  const v = action.verification
  const now = useNow(true)
  const left = countdown(v, now)
  const healthy = healthyFor(v)
  const silentSince = verificationSilentSince(action, now)
  const samples = latestSamples(v)
  const errLimit = v?.thresholds?.error_ratio
  const p95Limit = v?.thresholds?.p95_s
  const blockers = v?.blockers ?? []

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        {left ? (
          <p className="flex items-baseline gap-2 text-sm">
            <span className="text-muted-foreground">Time left to verify</span>
            <span
              role="timer"
              aria-live="off"
              className="font-mono text-lg font-bold text-foreground tabular-nums"
            >
              {formatClock(left.remainingS)}
            </span>
          </p>
        ) : silentSince ? (
          <p className="text-sm font-bold text-warning-text">
            Nothing has reported on verification since {formatUtcTimestamp(silentSince)}, when the action was
            executed. Only the backend decides the outcome; this is still waiting for it.
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">Verification is starting.</p>
        )}
        {healthy ? (
          <p className="text-sm text-foreground">
            Healthy for {healthy.seconds} of {healthy.of} s
          </p>
        ) : null}
      </div>

      {left?.expired ? (
        <p className="text-sm text-muted-foreground">
          The time is up. Only the backend decides the outcome, so this is still verifying.
          Waiting for the backend&apos;s result.
        </p>
      ) : null}

      {samples.length > 0 ? (
        <ScrollBox>
          <table className="w-full min-w-[28rem] text-left text-sm">
            <caption className="sr-only">Latest values against the success limits</caption>
            <thead>
              <tr className="border-b text-[13px] text-muted-foreground">
                <th scope="col" className="py-1 pr-4 font-bold">Service</th>
                <th scope="col" className="py-1 pr-4 font-bold">
                  5xx ratio{errLimit !== undefined ? `, needs below ${percent(errLimit)}` : ''}
                </th>
                <th scope="col" className="py-1 pr-4 font-bold">
                  p95{p95Limit !== undefined ? `, needs below ${seconds(p95Limit)}` : ''}
                </th>
                <th scope="col" className="py-1 font-bold">Alerts firing</th>
              </tr>
            </thead>
            <tbody>
              {samples.map((s) => (
                <tr key={s.service} className="border-b last:border-b-0">
                  <th scope="row" className="py-1 pr-4 font-normal wrap-anywhere">{s.service}</th>
                  <td className="py-1 pr-4">
                    {s.err_ratio === null ? (
                      <span className="text-muted-foreground">no data</span>
                    ) : (
                      <Value over={errLimit !== undefined && s.err_ratio >= errLimit}>
                        {percent(s.err_ratio)}
                      </Value>
                    )}
                  </td>
                  <td className="py-1 pr-4">
                    {s.p95_s === null ? (
                      <span className="text-muted-foreground">no data</span>
                    ) : (
                      <Value over={p95Limit !== undefined && s.p95_s >= p95Limit}>{seconds(s.p95_s)}</Value>
                    )}
                  </td>
                  <td className="py-1 wrap-anywhere">{s.alerts.length > 0 ? s.alerts.join(', ') : 'none'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollBox>
      ) : null}

      {blockers.length > 0 ? (
        <div className="flex flex-col gap-1">
          <FieldLabel>Still blocking</FieldLabel>
          <ul className="flex flex-col gap-1 text-sm">
            {blockers.map((b) => (
              <li key={b.text} className="wrap-anywhere">{b.text}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}

/** After approval: the five steps, one status line, and verification while it runs. */
export function ProgressPanel({
  action,
  headingRef,
  approvalExpired = false,
}: {
  action: ActionRecord
  headingRef: Ref<HTMLHeadingElement>
  /** An approved action whose approval ran out will not start: the status line says so. */
  approvalExpired?: boolean
}) {
  const phase = actionPhase(action)
  const steps = stepStates(phase)
  if (!steps) return null

  return (
    <section aria-label="Execution progress" className="flex flex-col gap-3">
      <h3 ref={headingRef} tabIndex={-1} className="text-sm font-bold text-foreground outline-none">
        Execution progress
      </h3>
      <ol className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {steps.map((state, i) => (
          <li
            key={STEPS[i]}
            aria-current={state === 'current' ? 'step' : undefined}
            className={cn(
              'flex items-center gap-1.5',
              state === 'current' ? 'font-bold text-foreground' : 'text-muted-foreground',
            )}
          >
            <StepIcon state={state} />
            {STEPS[i]}
            <span className="sr-only">
              {state === 'done' ? ', done' : state === 'stopped' ? ', stopped' : state === 'pending' ? ', not yet' : ''}
            </span>
          </li>
        ))}
      </ol>
      <p role="status" className="text-sm text-foreground">
        {phase === 'approved' && approvalExpired
          ? 'Approved, but the approval has expired. Nothing will start.'
          : ANNOUNCEMENT[phase]}
      </p>
      {phase === 'verifying' ? <VerifyingDetails action={action} /> : null}
    </section>
  )
}

const NOT_APPLIED = 'Nothing was changed in the cluster.'
const MAYBE_APPLIED = 'The change may have been applied. Check the Deployment before doing anything else.'
const NO_NEXT_STEP = 'No next step was recorded. Check the other ranked hypotheses before trying again.'

/**
 * The end of the run. Green marks only a remediation the backend confirmed (DESIGN.md, "Green,
 * defined"): not verified, unknown and failed show the reason and a next step, and are never green.
 */
export function OutcomePanel({ action }: { action: ActionRecord }) {
  const phase = actionPhase(action)
  if (phase !== 'verified' && phase !== 'not_verified' && phase !== 'unknown' && phase !== 'failed') {
    return null
  }
  const v = action.verification
  const result = action.result

  let reason: string | null
  let nextStep: string | null
  if (phase === 'failed') {
    reason = [result?.reason, result?.code ? `(${result.code})` : null].filter(Boolean).join(' ') || 'No reason was recorded.'
    nextStep = result?.outcome === 'refused' ? NOT_APPLIED : MAYBE_APPLIED
  } else if (phase === 'verified') {
    reason = v?.reason ?? null
    nextStep = null
  } else {
    reason =
      v?.reason ??
      (phase === 'unknown' ? 'Recovery could not be checked.' : 'Recovery was not confirmed.')
    nextStep = v?.next_step ?? NO_NEXT_STEP
  }

  const confirmed = phase === 'verified'
  return (
    <section
      aria-label="Outcome"
      className={cn(
        'flex flex-col gap-2 border-l-[3.5px] pl-4',
        confirmed ? 'border-healthy' : phase === 'failed' ? 'border-critical' : 'border-warning',
      )}
    >
      <h3 className="flex items-center gap-2 text-base font-bold text-foreground">
        {confirmed ? <CheckIcon aria-hidden="true" className="size-4 text-healthy" /> : null}
        {PHASE_LABELS[phase]}
      </h3>
      {reason ? <p className="max-w-prose text-sm wrap-anywhere text-foreground">{reason}</p> : null}
      {confirmed ? (
        <p className="text-sm text-muted-foreground">
          Verified at {formatUtcTimestamp(action.verified_at)}. The services were healthy after the
          action; that shows recovery, not that the action is why.
        </p>
      ) : null}
      {nextStep ? (
        <p className="max-w-prose text-sm text-foreground">
          <span className="font-bold">Next step: </span>
          {nextStep}
        </p>
      ) : null}
    </section>
  )
}
