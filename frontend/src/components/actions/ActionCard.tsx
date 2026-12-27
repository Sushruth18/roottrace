import { Fragment, useEffect, useRef, useState } from 'react'
import { ShieldAlertIcon, UserCheckIcon } from 'lucide-react'

import { ActionStatusBadge } from '@/components/actions/ActionStatusBadge'
import { ApprovalDialog } from '@/components/actions/ApprovalDialog'
import { DecisionForm } from '@/components/actions/DecisionForm'
import { DecisionRecord } from '@/components/actions/DecisionRecord'
import { ConfigMapIdentity, DiffView, DryRunNotes } from '@/components/actions/DryRunPanel'
import { ProgressPanel } from '@/components/actions/ProgressPanel'
import { ResultBand } from '@/components/actions/ResultBand'
import { Part } from '@/components/incident/Part'
import { Band, StreetColumn } from '@/components/street/Band'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { actionPhase, approvalExpiry, canBlock, canCancel, canRequestDryRun, configMapHold, dryRunReturned } from '@/lib/actionState'
import { finalLine, notAllowedReason, reasonGoneSentence, serverBlockReason } from '@/lib/actionReason'
import { actionBand } from '@/lib/actionSteps'
import { fixPhrase } from '@/lib/actionStory'
import { ApiError } from '@/lib/apiError'
import { useDraft } from '@/lib/drafts'
import { describeError } from '@/lib/describeError'
import type { PeopleById } from '@/lib/people'
import { useApproveAndExecute, useExecuteAction } from '@/lib/queries'
import { RISK_STYLES, actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import { useBringIntoViewOnce } from '@/lib/useBringIntoViewOnce'
import { useNow } from '@/lib/useNow'
import { useSingleFlight } from '@/lib/useSingleFlight'
import { useStartCheck } from '@/lib/useStartCheck'
import { useDryRunRequest } from '@/lib/useDryRunRequest'
import { takeFocusIfLost } from '@/lib/takeFocusIfLost'
import { cn } from '@/lib/utils'
import type { ActionRecord } from '@/types/api'

/** The server's words end in a full stop, so the sentence after them reads as a new one. */
const asSentence = (text: string) => (/[.!?]$/.test(text.trim()) ? text : `${text.trim()}.`)

export function ActionCard({
  action,
  writtenBy,
  fromRun = null,
  people,
  firstAlertAt = null,
  incidentClosed = false,
  runInProgress = false,
  fresh = false,
  onResultShown,
}: {
  action: ActionRecord
  writtenBy?: string | null
  /** "From the earlier run, started …" when an earlier run proposed it (after a re-run without an answer). */
  fromRun?: string | null
  /** Names by user id, for who decided. */
  people?: PeopleById
  /** The incident's first alert, for the time from it to verified. */
  firstAlertAt?: string | null
  /** The backend has closed the incident already. */
  incidentClosed?: boolean
  /** An investigation is running: Re-run is not available until it ends. */
  runInProgress?: boolean
  /** Its result arrived while the page was open and has not been shown yet. */
  fresh?: boolean
  onResultShown?: () => void
}) {
  const aiTimes = useAiTimes()
  const phase = actionPhase(action)
  const noun = actionNoun(action.action_id)
  const configMap = action.action_id === 'revert_configmap'
  const name = configMap ? 'Revert ConfigMap' : `${capitalize(humanize(action.action_id))} on ${action.target}`
  const titleId = `action-title-${action.id}`

  const cardRef = useRef<HTMLElement>(null)
  const progressRef = useRef<HTMLHeadingElement>(null)
  const progressSectionRef = useRef<HTMLElement>(null)
  const resultRef = useRef<HTMLElement>(null)
  const approveRef = useRef<HTMLButtonElement>(null)
  const blockRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)

  const [openedHash, setOpenedHash] = useState<string | null>(null)
  const [approvalOpen, setApprovalOpen] = useState(false)
  const [approveReason, setApproveReason] = useDraft(`approve ${action.id}`)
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
  // The result opens the card, above what the approval brought into view: it is brought in once too.
  const bringResultIntoView = useBringIntoViewOnce(resultRef, phase)
  // The server refused the approval or the start for good. The record says so once it is read again.
  const goneNow =
    phase === 'dry_run_done' || phase === 'approved'
      ? (reasonGoneSentence(approveFlow.error) ?? reasonGoneSentence(refusal))
      : null
  // Nothing that takes the action further is offered while this is set. Cancel and Block are.
  const held = goneNow ?? notAllowedReason(action) ?? configMapHold(action)
  const blockReason = serverBlockReason(action)
  const dryRun = useDryRunRequest(action, held)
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
          configMapHash: configMap ? openedHash : undefined,
          payload: { typed_target: typedTarget, reason: reason.trim() },
        })
        .catch(() => null)
      // Approval went through: the dialog's work is done, whether or not the start was accepted.
      if (result) {
        setApprovalOpen(false)
        setApproveReason('')
        bringProgressIntoView()
        bringResultIntoView()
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
  const canExecute = phase === 'approved' && !expiry.expired && !unknownStart && !held
  const executeError =
    phase === 'approved' && !expiry.expired && !executeNow.isPending && !held ? refusal : null
  const notStarted = phase === 'approved' && !expiry.expired && !held && startCheck.state.kind === 'checked'

  const params = Object.entries(action.params ?? {})
  const canOpenApproval = phase === 'dry_run_done' && dryRunReturned(action) && !unknownStart && !held
  const canBlockNow = canBlock(action) && !unknownStart && !goneNow
  const canCancelNow = canCancel(action) && !goneNow
  // With nothing else to do, Cancel is the way on: a button like the others, not quiet text at the far right.
  const onlyCancel = !dryRun.canRequest && !canOpenApproval && !canExecute && !canBlockNow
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
  // The button for the next step goes when the server stops allowing it: focus goes to the step's name, above why.
  const wasHeld = useRef(Boolean(held))
  useEffect(() => {
    const became = Boolean(held) && !wasHeld.current
    wasHeld.current = Boolean(held)
    if (became) takeFocusIfLost(progressRef.current)
  }, [held])

  const ended = ['verified', 'not_verified', 'unknown', 'failed'].includes(phase)
  const decided = phase === 'blocked' || phase === 'cancelled'
  // The buttons go once this person's decision is in. Focus goes on to the line that records it.
  const sentDecision = useRef(false)
  const decisionTextRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (decided && sentDecision.current) takeFocusIfLost(decisionTextRef.current)
  }, [decided])
  const hasDiff = action.dry_run_diff != null && !dryRun.refusal
  const decisionRecord = (
    <DecisionRecord action={action} approvalExpired={expiry.expired} people={people} textRef={decisionTextRef} />
  )
  const badges = (
    <div className="flex flex-wrap items-center gap-2">
      {/* The finished band says "confirmed by remediation" itself, once. */}
      {phase === 'verified' ? null : <ActionStatusBadge action={action} approvalExpired={expiry.expired} />}
      <Badge variant="outline" className={RISK_STYLES[action.risk]}>
        {capitalize(action.risk)} risk
      </Badge>
      {canBlock(action) ? (
        <Badge variant="outline" className="border-transparent bg-warning-tint text-warning-text">
          <ShieldAlertIcon aria-hidden="true" />
          Requires human approval
        </Badge>
      ) : decided ? null : (
        <Badge variant="outline" className="border-line-strong text-ink">
          <UserCheckIcon aria-hidden="true" />
          Approved by a person
        </Badge>
      )}
    </div>
  )
  const effect = action.expected_effect ? aiTimes(action.expected_effect) : 'None given.'

  return (
    <article ref={cardRef} tabIndex={-1} aria-labelledby={titleId} className="flex flex-col outline-none">
      {ended ? (
        <ResultBand
          ref={resultRef}
          action={action}
          fromRun={fromRun}
          people={people}
          firstAlertAt={firstAlertAt}
          incidentClosed={incidentClosed}
          runInProgress={runInProgress}
          fresh={fresh}
          onShown={onResultShown}
        />
      ) : (
        <Band as="header" tone={actionBand(action)}>
          <StreetColumn className="flex flex-col items-start gap-4 pt-11 pb-11 max-[901px]:pt-9 max-[901px]:pb-9">
            {fromRun ? (
              <p data-earlier-run="" className="text-base font-bold">
                {fromRun}
              </p>
            ) : null}
            <h2 id={configMap ? titleId : undefined} className="type-street-heading wrap-anywhere">
              {configMap ? name : canBlock(action) ? `Suggested fix: ${fixPhrase(action) ?? name}` : capitalize(fixPhrase(action) ?? name)}
            </h2>
            {badges}
            {configMap ? <ConfigMapIdentity action={action} /> : null}
            <div className="flex flex-col gap-1 text-[18px] leading-normal">
              <p className="max-w-[44em] wrap-anywhere">
                <span>Expected effect: </span>
                {effect}
              </p>
              {writtenBy && action.expected_effect ? <p className="text-[14px]">Expected effect written by {writtenBy}</p> : null}
            </div>
            {canBlock(action) && !held ? <p className="text-[18px] font-bold">Nothing changes until a person approves it.</p> : null}
          </StreetColumn>
        </Band>
      )}

      <Band tone="paper">
        <StreetColumn className="flex flex-col gap-12 pt-10 pb-15 max-[901px]:gap-10 max-[901px]:pt-8 max-[901px]:pb-12">
          <ProgressPanel
            action={action}
            headingRef={progressRef}
            sectionRef={progressSectionRef}
            approvalExpired={expiry.expired}
            startUnknown={unknownStart}
            held={held}
          >
            <div className="flex flex-col gap-5 text-[17px] leading-normal empty:hidden">
              <DryRunNotes dryRun={dryRun} />

              {unknownStart ? (
                <StartUnknown failure={startCheck.state.kind === 'checking' ? startCheck.state.failure : null} onCheck={() => void startCheck.checkNow()} />
              ) : null}

              {expiry.expired ? <ApprovalExpired at={expiry.at} byServer={expiry.by === 'server'} refusal={refusal} nowMs={now} /> : null}

              {/* The server's words. It stops nothing, so it is ordinary text. */}
              {action.newer_run_note ? <p className="max-w-prose wrap-anywhere">{action.newer_run_note}</p> : null}

              {notStarted ? (
                <p className="max-w-prose">
                  Starting it got no answer, and the check shows it did not start. You can start it again, or cancel it.
                </p>
              ) : null}

              {executeError ? (
                <p role="alert" className="max-w-prose font-bold text-critical-text">
                  Approved, but starting the execution failed:{' '}
                  <span className="wrap-anywhere">{asSentence(describeError(executeError))}</span> Nothing retries on
                  its own. You can start it again, or cancel it.
                </p>
              ) : null}

              {blockReason ? <p className="max-w-prose text-[18px] wrap-anywhere">{asSentence(blockReason)}</p> : null}
              {phase === 'blocked' || goneNow ? <p className="max-w-prose">{finalLine(runInProgress)}</p> : null}

              {!onlyCancel || canCancelNow ? (
                <div className="flex flex-wrap items-center gap-3">
                  {dryRun.canRequest ? (
                    <Button type="button" variant="solid" size="street" disabled={dryRun.pending} onClick={dryRun.request}>
                      Request dry-run
                    </Button>
                  ) : null}
                  {canOpenApproval ? (
                    <Button ref={approveRef} type="button" variant="solid" size="street" onClick={openApproval}>
                      Approve {noun}
                    </Button>
                  ) : null}
                  {canExecute ? (
                    <Button type="button" variant="solid" size="street" onClick={execute} disabled={executeNow.isPending}>
                      {executeNow.isPending ? 'Starting…' : 'Execute approved action'}
                    </Button>
                  ) : null}
                  {/* Secondary: never the filled button, whatever the step. */}
                  <div className={cn('flex flex-wrap items-center gap-3', !onlyCancel && 'sm:ml-auto')}>
                    {canBlockNow ? (
                      <Button
                        ref={blockRef}
                        type="button"
                        variant="line"
                        size="street"
                        aria-expanded={decision === 'block'}
                        onClick={() => toggleDecision('block')}
                      >
                        Block action
                      </Button>
                    ) : null}
                    {canCancelNow ? (
                      <Button
                        ref={cancelRef}
                        type="button"
                        variant={onlyCancel ? 'line' : 'band'}
                        size="street"
                        aria-expanded={decision === 'cancel'}
                        onClick={() => toggleDecision('cancel')}
                      >
                        Cancel action
                      </Button>
                    ) : null}
                  </div>
                </div>
              ) : null}
              {dryRun.canRequest && !dryRun.refusal ? <p>Approval needs a dry-run first.</p> : null}

              {decision && (decision === 'block' ? canBlockNow : canCancelNow) ? (
                <DecisionForm
                  key={decision}
                  action={action}
                  decision={decision}
                  opener={decision === 'block' ? blockRef : cancelRef}
                  onSent={() => {
                    sentDecision.current = true
                  }}
                  onClose={() => setDecision(null)}
                />
              ) : null}
            </div>
          </ProgressPanel>
          {decided ? decisionRecord : null}

          <div className="grid grid-cols-1 gap-x-12 gap-y-10 min-[901px]:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-10">
              <Part title="Rationale" meta={writtenBy ? `Written by ${writtenBy}` : null}>
                <p className="max-w-prose text-[17px] leading-normal wrap-anywhere">
                  {action.rationale ? aiTimes(action.rationale) : 'None given.'}
                </p>
              </Part>
              {ended ? (
                <Part title="Expected effect">
                  <p className="max-w-prose text-[17px] leading-normal wrap-anywhere">{effect}</p>
                </Part>
              ) : null}
              {!configMap || ended ? (
                <Part title={name} titleId={titleId}>
                  <div className="flex flex-col gap-4">
                    {ended ? badges : null}
                    {configMap ? <ConfigMapIdentity action={action} /> : (
                      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-1.5 text-base">
                        <dt className="text-ink-muted">Target</dt>
                        <dd translate="no" className="font-bold wrap-anywhere">
                          {action.target}
                        </dd>
                        {params.length > 0 ? (
                          params.map(([key, value]) => (
                            <Fragment key={key}>
                              <dt className="text-ink-muted">{key}</dt>
                              <dd className="wrap-anywhere">{String(value)}</dd>
                            </Fragment>
                          ))
                        ) : (
                          <>
                            <dt className="text-ink-muted">Parameters</dt>
                            <dd>none</dd>
                          </>
                        )}
                      </dl>
                    )}
                  </div>
                </Part>
              ) : null}
              {decided ? null : decisionRecord}
            </div>
            {hasDiff || !canRequestDryRun(action) ? (
              <Part title="Dry-run result">
                {hasDiff ? (
                  <DiffView action={action} />
                ) : (
                  <p className="text-base text-ink-muted">No dry-run result was stored for this action.</p>
                )}
              </Part>
            ) : null}
          </div>
        </StreetColumn>
      </Band>

      <ApprovalDialog
        action={action}
        open={approvalOpen}
        openedHash={openedHash}
        pending={approveFlow.isPending}
        error={approveFlow.isError ? approveFlow.error : null}
        reason={approveReason}
        onReasonChange={setApproveReason}
        onSubmit={approve}
        onClose={() => setApprovalOpen(false)}
        opener={approveRef}
        fromRun={fromRun}
        held={held}
        runInProgress={runInProgress}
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
      <p role="status" className="font-bold text-warning-text">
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
        <Button type="button" variant="line" size="street" onClick={onCheck}>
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
    <section aria-label="Approval expired" className="flex max-w-[52rem] flex-col gap-2 rounded-chip border-3 border-warning bg-amber px-5 py-4">
      <p className="text-[20px] leading-snug font-extrabold">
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
      <p>
        To try again: cancel this action, then choose Re-run investigation at the top of the page. A new action
        is proposed only if the new run proposes one again, and it needs its own dry-run and approval.
      </p>
    </section>
  )
}
