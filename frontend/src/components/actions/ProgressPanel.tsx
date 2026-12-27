import { AlertTriangleIcon } from 'lucide-react'
import type { ReactNode, Ref } from 'react'

import { StepRow } from '@/components/street/StepRow'
import {
  StreetTable,
  StreetTableBody,
  StreetTableCell,
  StreetTableHead,
  StreetTableHeader,
  StreetTableRow,
} from '@/components/street/StreetTable'
import {
  actionPhase,
  countdown,
  formatClock,
  healthyFor,
  latestSamples,
  verificationSilentSince,
  type ActionPhase,
} from '@/lib/actionState'
import { actionSteps } from '@/lib/actionSteps'
import { configMapOutcome, executingLine } from '@/lib/actionStory'
import { formatIstDateTime } from '@/lib/time'
import { useNow } from '@/lib/useNow'
import type { ActionRecord } from '@/types/api'

/** One line per phase for the live region. It changes with the status, not with the clock. */
const ANNOUNCEMENT: Partial<Record<ActionPhase, string>> = {
  proposed: 'Waiting for a dry-run.',
  dry_run_done: 'Dry-run done. Waiting for a person to approve it.',
  approved: 'Approved. Waiting for execution to start.',
  verifying: 'Verifying. Checking that the services recovered.',
  verified: 'The check passed.', // "Confirmed by remediation" is said once, in the finished band
  not_verified: 'Not verified. Recovery was not confirmed.',
  unknown: 'Unknown. Recovery could not be checked.',
  failed: 'Execution failed.',
  blocked: 'Blocked. Nothing will run.',
  cancelled: 'Cancelled. Nothing will run.',
}

/** From the approval on, the panel is the execution's progress. */
const IN_PROGRESS: readonly ActionPhase[] = ['approved', 'executing', 'verifying', 'verified', 'not_verified', 'unknown', 'failed']

const percent = (ratio: number) => `${Number((ratio * 100).toFixed(1))}%`
const seconds = (s: number) => `${Number(s.toFixed(3))} s`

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

const TIMER = 'font-mono text-[34px] leading-none font-bold tabular-nums'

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
  // blockers are the problems of the last check that failed. Once healthy_since is set the checks since have
  // passed, so they no longer block anything.
  const blockers = v?.healthy_since ? [] : (v?.blockers ?? [])
  const errHead = `5xx ratio${errLimit !== undefined ? `, needs below ${percent(errLimit)}` : ''}`
  const p95Head = `p95${p95Limit !== undefined ? `, needs below ${seconds(p95Limit)}` : ''}`

  return (
    <div className="flex flex-col gap-5 text-[17px] leading-normal">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        {left ? (
          <p className="flex flex-wrap items-baseline gap-3">
            <span>Time left to verify</span>
            <span role="timer" aria-live="off" className={TIMER}>
              {formatClock(left.remainingS)}
            </span>
          </p>
        ) : silentSince ? (
          <p className="font-bold text-warning-text">
            Nothing has reported on verification since {formatIstDateTime(silentSince)}, when the action was
            executed. Only the backend decides the outcome; this is still waiting for it.
          </p>
        ) : (
          <p className="text-ink-muted">Verification is starting.</p>
        )}
        {healthy ? (
          <p className="font-bold">
            Healthy for {healthy.seconds} of {healthy.of} s
          </p>
        ) : null}
      </div>

      {left?.expired ? (
        <p className="text-ink-muted">
          The time is up. Only the backend decides the outcome, so this is still verifying.
          Waiting for the backend&apos;s result.
        </p>
      ) : null}

      {samples.length > 0 ? (
        <StreetTable>
          <caption className="sr-only">Latest values against the success limits</caption>
          <StreetTableHeader>
            <StreetTableRow className="hover:bg-transparent">
              <StreetTableHead>Service</StreetTableHead>
              <StreetTableHead>{errHead}</StreetTableHead>
              <StreetTableHead>{p95Head}</StreetTableHead>
              <StreetTableHead>Alerts firing</StreetTableHead>
            </StreetTableRow>
          </StreetTableHeader>
          <StreetTableBody>
            {samples.map((s) => (
              <StreetTableRow key={s.service}>
                <StreetTableCell role="rowheader" translate="no" className="font-bold wrap-anywhere max-[701px]:col-span-full">
                  {s.service}
                </StreetTableCell>
                <StreetTableCell data-label={errHead} className="max-[701px]:col-span-full">
                  {s.err_ratio === null ? (
                    <span className="text-ink-muted">no data</span>
                  ) : (
                    <Value over={errLimit !== undefined && s.err_ratio >= errLimit}>{percent(s.err_ratio)}</Value>
                  )}
                </StreetTableCell>
                <StreetTableCell data-label={p95Head} className="max-[701px]:col-span-full">
                  {s.p95_s === null ? (
                    <span className="text-ink-muted">no data</span>
                  ) : (
                    <Value over={p95Limit !== undefined && s.p95_s >= p95Limit}>{seconds(s.p95_s)}</Value>
                  )}
                </StreetTableCell>
                <StreetTableCell data-label="Alerts firing" className="wrap-anywhere max-[701px]:col-span-full">
                  {s.alerts ? s.alerts.join(', ') || 'none' : 'no data'}
                </StreetTableCell>
              </StreetTableRow>
            ))}
          </StreetTableBody>
        </StreetTable>
      ) : null}

      {blockers.length > 0 ? (
        <div className="flex flex-col gap-1">
          <p className="text-[17px] font-bold">Still blocking</p>
          <ul className="flex flex-col gap-1">
            {blockers.map((b) => (
              <li key={b.text} className="wrap-anywhere">{b.text}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}

/** How long since the person approved, while the executor works: it ticks, the status line does not. */
function SinceApproval({ approvedAt }: { approvedAt: string }) {
  const now = useNow(true)
  const elapsedS = Math.max(0, Math.floor((now - Date.parse(approvedAt)) / 1000))
  return (
    <p className="flex flex-wrap items-baseline gap-3 text-[17px]">
      <span>Since approval</span>
      <span role="timer" aria-live="off" className={TIMER}>
        {formatClock(elapsedS)}
      </span>
    </p>
  )
}

/**
 * The whole life of an action as one row of steps, then the step it stands at: a status line and what belongs to
 * that step. From the approval on it is the "Execution progress" region, and what an approval brings into view.
 */
export function ProgressPanel({
  action,
  headingRef,
  sectionRef,
  approvalExpired = false,
  startUnknown = false,
  held = null,
  children,
}: {
  action: ActionRecord
  headingRef: Ref<HTMLHeadingElement>
  /** Set only while the panel is the execution's progress: brought into view after an approval. */
  sectionRef?: Ref<HTMLElement>
  /** An approved action whose approval ran out will not start: the status line says so. */
  approvalExpired?: boolean
  /** A start got no answer: the card says that, so the status line does not ask for an approval. */
  startUnknown?: boolean
  /** Why the server will not take it further: said here, instead of asking for a dry-run or an approval. */
  held?: string | null
  /** What a person can do at this step, and anything that went wrong. */
  children?: ReactNode
}) {
  const phase = actionPhase(action)
  const steps = actionSteps(action)
  const inProgress = IN_PROGRESS.includes(phase)
  const configMap = action.action_id === 'revert_configmap'
  const reason = phase === 'verified' ? action.verification?.reason : null
  const approvedAt =
    phase === 'executing' && action.latest_approval?.decision === 'approve' && !Number.isNaN(Date.parse(action.latest_approval.created_at))
      ? action.latest_approval.created_at
      : null

  return (
    <section
      ref={inProgress ? sectionRef : undefined}
      aria-label={inProgress ? 'Execution progress' : 'Steps of this action'}
      className="flex flex-col gap-8"
    >
      <StepRow label="Steps" lastWidth="48px" steps={steps} />
      <div className="flex flex-col gap-4">
        <h3 ref={headingRef} tabIndex={-1} className="type-street-heading self-start outline-none">
          {steps.find((step) => step.here)?.label}
        </h3>
        <p role="status" className="max-w-prose text-[18px] leading-normal font-bold">
          {phase === 'approved' && approvalExpired
            ? (held ?? 'Approved, but the approval has expired. Nothing will start.')
            : phase === 'executing'
              ? (configMap && action.result ? executingLine(action) : `Executing. ${executingLine(action)}`)
              : phase === 'dry_run_done' && startUnknown
                ? null
                : (held ?? ANNOUNCEMENT[phase])}
          {configMap && phase === 'verifying' ? ` ${configMapOutcome(action)}` : null}
          {configMap && phase === 'failed' && action.result?.needs_inspection ? ' Manual inspection required.' : null}
        </p>
        {configMap && phase === 'executing' && action.result?.reason ? (
          <p className="max-w-prose text-[17px] wrap-anywhere">{action.result.reason}</p>
        ) : null}
        {approvedAt ? <SinceApproval approvedAt={approvedAt} /> : null}
        {phase === 'verifying' ? <VerifyingDetails action={action} /> : null}
        {/* What the check saw, in the backend's words. */}
        {reason ? <p className="max-w-prose text-[17px] leading-normal wrap-anywhere">{reason}</p> : null}
        {children}
      </div>
    </section>
  )
}
