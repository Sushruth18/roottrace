import { useEffect, useRef, useState } from 'react'
import { ShieldAlertIcon } from 'lucide-react'

import { ActionStatusBadge } from '@/components/actions/ActionStatusBadge'
import { ApprovalDialog } from '@/components/actions/ApprovalDialog'
import { DecisionForm } from '@/components/actions/DecisionForm'
import { DecisionRecord } from '@/components/actions/DecisionRecord'
import { DryRunPanel } from '@/components/actions/DryRunPanel'
import { FinishedPanel, OutcomePanel, ProgressPanel } from '@/components/actions/ProgressPanel'
import { FieldLabel } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { actionPhase, approvalExpiry, canBlock, canCancel, dryRunReturned } from '@/lib/actionState'
import { ApiError } from '@/lib/apiError'
import { describeError } from '@/lib/describeError'
import type { PeopleById } from '@/lib/people'
import { useApproveAndExecute, useExecuteAction } from '@/lib/queries'
import { RISK_STYLES, actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import { useBringIntoViewOnce } from '@/lib/useBringIntoViewOnce'
import { useNow } from '@/lib/useNow'
import { useSingleFlight } from '@/lib/useSingleFlight'
import { useStartCheck } from '@/lib/useStartCheck'
import type { ActionRecord } from '@/types/api'

/** The server's words end in a full stop, so the sentence after them reads as a new one. */
const asSentence = (text: string) => (/[.!?]$/.test(text.trim()) ? text : `${text.trim()}.`)

export function ActionCard({
  action,
  writtenBy,
  fromRun = null,
  people,
  firstAlertAt = null,
  heldBecause = null,
}: {
  action: ActionRecord
  writtenBy?: string | null
  /** "From the earlier run, started …" when an earlier run proposed it (after a re-run without an answer). */
  fromRun?: string | null
  /** Names by user id, for who decided. */
  people?: PeopleById
  /** The incident's first alert, for the time from it to verified. */
  firstAlertAt?: string | null
  /** Why the server will neither dry-run nor approve it (its hypothesis was rejected, say): neither is offered. */
  heldBecause?: string | null
}) {
  const aiTimes = useAiTimes()
  const phase = actionPhase(action)
  const noun = actionNoun(action.action_id)
  const titleId = `action-title-${action.id}`

  const cardRef = useRef<HTMLElement>(null)
  const progressRef = useRef<HTMLHeadingElement>(null)
  const progressSectionRef = useRef<HTMLElement>(null)
  const approveRef = useRef<HTMLButtonElement>(null)
  const blockRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)

  const [openedHash, setOpenedHash] = useState<string | null>(null)
  const [approvalOpen, setApprovalOpen] = useState(false)
  const [decision, setDecision] = useState<'block' | 'cancel' | null>(null)

  const approveFlow = useApproveAndExecute(action.incident_id)
  const executeNow = useExecuteAction(action.incident_id)
  const run = useSingleFlight()
  // A start the server answered with a refusal, and a start that got no answer at all.
  const [refusal, setRefusal] = useState<ApiError | null>(null)
  const startCheck = useStartCheck(action.incident_id)
  const now = useNow(phase === 'approved')
  // After an approval the progress is often below the fold, and nothing else on screen moves for a while.
  const bringProgressIntoView = useBringIntoViewOnce(progressSectionRef, phase)
  const expiry = approvalExpiry(action, now, refusal?.code ?? null)

  /** What the attempt to start ended with: started, refused (the server said why), or not known. */
  const settleStart = (err: Error | null) => {
    if (err === null) return
    if (err instanceof ApiError) setRefusal(err)
    else startCheck.begin()
  }
  const forgetStart = () => {
    setRefusal(null)
    startCheck.reset()
  }

  const openApproval = () => {
    approveFlow.reset()
    setOpenedHash(action.action_hash)
    setApprovalOpen(true)
  }

  const approve = ({ typedTarget, reason }: { typedTarget: string; reason: string }) =>
    run(async () => {
      forgetStart()
      const result = await approveFlow
        .mutateAsync({
          actionId: action.id,
          payload: { typed_target: typedTarget, reason: reason.trim() },
        })
        .catch(() => null)
      // Approval went through: the dialog's work is done, whether or not the start was accepted.
      if (result) {
        setApprovalOpen(false)
        bringProgressIntoView()
        settleStart(result.executeError)
      }
    })

  const execute = () =>
    run(async () => {
      forgetStart()
      await executeNow.mutateAsync(action.id).then(
        () => settleStart(null),
        (err: unknown) => settleStart(err instanceof Error ? err : new Error(String(err))),
      )
    })

  // Approved but not started. A start with no answer may have reached the server: until a check says
  // otherwise, Execute is not offered. An approval that ran out cannot start anything.
  // The card may still read "dry-run done" if every read since the approval is on its way.
  const unknownStart = startCheck.state.kind === 'checking' && (phase === 'approved' || phase === 'dry_run_done')
  const canExecute = phase === 'approved' && !expiry.expired && !unknownStart
  const executeError =
    phase === 'approved' && !expiry.expired && !executeNow.isPending ? refusal : null
  const notStarted = phase === 'approved' && !expiry.expired && startCheck.state.kind === 'checked'

  const params = Object.entries(action.params ?? {})
  const canOpenApproval = phase === 'dry_run_done' && dryRunReturned(action) && !unknownStart && !heldBecause
  const toggleDecision = (next: 'block' | 'cancel') => setDecision((cur) => (cur === next ? null : next))

  // When the dry-run result arrives, Request dry-run goes away. If it had focus, focus fell to <body>:
  // it moves on to the next step, Approve. Focus anywhere else on the page stays where it is.
  const couldOpenApproval = useRef(canOpenApproval)
  useEffect(() => {
    const became = canOpenApproval && !couldOpenApproval.current
    couldOpenApproval.current = canOpenApproval
    if (!became) return
    const active = document.activeElement
    if (active === null || active === document.body) approveRef.current?.focus()
  }, [canOpenApproval])

  return (
    <article
      ref={cardRef}
      tabIndex={-1}
      aria-labelledby={titleId}
      className="flex flex-col gap-6 outline-none"
    >
      <header className="flex flex-col gap-3">
        {fromRun ? (
          <p data-earlier-run="" className="text-[13px] font-bold text-ink">
            {fromRun}
          </p>
        ) : null}
        <h2 id={titleId} className="text-xl font-bold wrap-anywhere text-foreground">
          {capitalize(humanize(action.action_id))} on {action.target}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <ActionStatusBadge action={action} />
          <Badge variant="outline" className={RISK_STYLES[action.risk]}>
            {capitalize(action.risk)} risk
          </Badge>
          <Badge variant="outline" className="border-transparent bg-warning-tint text-warning-text">
            <ShieldAlertIcon aria-hidden="true" />
            Requires human approval
          </Badge>
        </div>
      </header>

      <FinishedPanel action={action} firstAlertAt={firstAlertAt} />

      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <FieldLabel>Rationale</FieldLabel>
          <p className="max-w-prose text-sm wrap-anywhere text-foreground">{action.rationale ? aiTimes(action.rationale) : 'None given.'}</p>
        </div>
        <div className="flex flex-col gap-1">
          <FieldLabel>Expected effect</FieldLabel>
          <p className="max-w-prose text-sm wrap-anywhere text-foreground">
            {action.expected_effect ? aiTimes(action.expected_effect) : 'None given.'}
          </p>
        </div>
        {writtenBy ? (
          <p className="text-[13px] text-muted-foreground md:col-span-2">Written by {writtenBy}</p>
        ) : null}
      </div>

      <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
        <div>
          <dt className="text-[13px] text-muted-foreground">Target</dt>
          <dd className="text-foreground">{action.target}</dd>
        </div>
        {params.length > 0 ? (
          params.map(([key, value]) => (
            <div key={key}>
              <dt className="text-[13px] text-muted-foreground">{key}</dt>
              <dd className="text-foreground">{String(value)}</dd>
            </div>
          ))
        ) : (
          <div>
            <dt className="text-[13px] text-muted-foreground">Parameters</dt>
            <dd className="text-muted-foreground">none</dd>
          </div>
        )}
      </dl>

      <DryRunPanel action={action} held={Boolean(heldBecause)} />
      <ProgressPanel
        action={action}
        headingRef={progressRef}
        sectionRef={progressSectionRef}
        approvalExpired={expiry.expired}
      />
      <OutcomePanel action={action} />
      <DecisionRecord action={action} approvalExpired={expiry.expired} people={people} />

      {unknownStart ? (
        <StartUnknown failure={startCheck.state.kind === 'checking' ? startCheck.state.failure : null} onCheck={() => void startCheck.checkNow()} />
      ) : null}

      {expiry.expired ? <ApprovalExpired at={expiry.at} byServer={expiry.by === 'server'} refusal={refusal} nowMs={now} /> : null}

      {notStarted ? (
        <p className="text-sm text-foreground">
          Starting it got no answer, and the check shows it did not start. You can start it again, or cancel it.
        </p>
      ) : null}

      {executeError ? (
        <p role="alert" className="text-sm text-critical-text">
          Approved, but starting the execution failed:{' '}
          <span className="wrap-anywhere">{asSentence(describeError(executeError))}</span> Nothing retries on
          its own. You can start it again, or cancel it.
        </p>
      ) : null}

      {heldBecause ? <p className="max-w-prose text-sm font-bold text-foreground">{heldBecause}</p> : null}

      {canOpenApproval || canExecute || (canBlock(action) && !unknownStart) || canCancel(action) ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-4">
          <div className="flex flex-wrap items-center gap-2">
            {canOpenApproval ? (
              <Button ref={approveRef} type="button" onClick={openApproval}>
                Approve {noun}
              </Button>
            ) : null}
            {canExecute ? (
              <Button type="button" onClick={execute} disabled={executeNow.isPending}>
                {executeNow.isPending ? 'Starting…' : 'Execute approved action'}
              </Button>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canBlock(action) && !unknownStart ? (
              <Button
                ref={blockRef}
                type="button"
                variant="outline"
                aria-expanded={decision === 'block'}
                onClick={() => toggleDecision('block')}
              >
                Block action
              </Button>
            ) : null}
            {canCancel(action) ? (
              <Button
                ref={cancelRef}
                type="button"
                variant="ghost"
                aria-expanded={decision === 'cancel'}
                onClick={() => toggleDecision('cancel')}
              >
                Cancel action
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      {decision && (decision === 'block' ? canBlock(action) : canCancel(action)) ? (
        <DecisionForm
          key={decision}
          action={action}
          decision={decision}
          opener={decision === 'block' ? blockRef : cancelRef}
          onClose={() => setDecision(null)}
        />
      ) : null}

      <ApprovalDialog
        action={action}
        open={approvalOpen}
        openedHash={openedHash}
        pending={approveFlow.isPending}
        error={approveFlow.isError ? approveFlow.error : null}
        onSubmit={approve}
        onClose={() => setApprovalOpen(false)}
        opener={approveRef}
        fromRun={fromRun}
        succeeded={approveFlow.isSuccess}
        focusAfterSuccess={() => progressRef.current ?? cardRef.current}
      />
    </article>
  )
}

/** A start that got no answer: it may have reached the server, so it is checked before anything else. */
function StartUnknown({ failure, onCheck }: { failure: string | null; onCheck: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <p role="status" className="text-sm font-bold text-warning-text">
        {failure === null ? (
          "We don't know if it started. Checking…"
        ) : (
          <>
            We don&apos;t know if it started. The check failed too (
            <span className="wrap-anywhere">{failure}</span>); checking again every few seconds.
          </>
        )}
      </p>
      {failure !== null ? (
        <Button type="button" variant="outline" size="sm" onClick={onCheck}>
          Check again
        </Button>
      ) : null}
    </div>
  )
}

/**
 * The approval ran out (the server said so, or expires_at has passed). The backend approves only a fresh
 * dry-run, so this action cannot be approved again: a new one comes only from a new investigation run.
 */
function ApprovalExpired({
  at,
  byServer,
  refusal,
  nowMs,
}: {
  at: string | null
  byServer: boolean
  refusal: ApiError | null
  nowMs: number
}) {
  const when = at ? formatIstDateTime(at) : null
  // The server can refuse a token whose stored expiry is still ahead: that time is not printed, as it would
  // contradict the refusal.
  const atMs = at ? Date.parse(at) : NaN
  const stillAhead = !Number.isNaN(atMs) && atMs > nowMs
  return (
    <section aria-label="Approval expired" className="flex flex-col gap-1 border-l-2 border-warning pl-4 text-sm">
      <p className="font-bold text-foreground">
        {byServer && stillAhead && refusal?.code === 'approval_token_expired' ? (
          'The server reports this approval as expired.'
        ) : byServer ? (
          <>
            The server no longer accepts this approval
            {refusal ? <span className="font-normal wrap-anywhere"> ({refusal.message})</span> : null}.
            {stillAhead ? null : when ? ` It was valid until ${when}.` : ' No expiry time was recorded.'}
          </>
        ) : (
          `The approval expired at ${when}. It can no longer start this action.`
        )}
      </p>
      <p className="max-w-prose text-foreground">
        To try again: cancel this action, then choose Re-run investigation at the top of the page. A new action
        is proposed only if the new run proposes one again, and it needs its own dry-run and approval.
      </p>
    </section>
  )
}
