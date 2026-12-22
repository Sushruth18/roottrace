import { useRef, useState } from 'react'
import { ShieldAlertIcon } from 'lucide-react'

import { ActionStatusBadge } from '@/components/actions/ActionStatusBadge'
import { ApprovalDialog } from '@/components/actions/ApprovalDialog'
import { DecisionForm } from '@/components/actions/DecisionForm'
import { DecisionRecord } from '@/components/actions/DecisionRecord'
import { DryRunPanel } from '@/components/actions/DryRunPanel'
import { OutcomePanel, ProgressPanel } from '@/components/actions/ProgressPanel'
import { FieldLabel } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { actionPhase, canBlock, canCancel, dryRunReturned } from '@/lib/actionState'
import { describeError } from '@/lib/describeError'
import { useApproveAndExecute, useExecuteAction } from '@/lib/queries'
import { RISK_STYLES, actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import { useSingleFlight } from '@/lib/useSingleFlight'
import type { ActionRecord } from '@/types/api'

export function ActionCard({
  action,
  writtenBy,
  fromRun = null,
}: {
  action: ActionRecord
  writtenBy?: string | null
  /** "From the earlier run, started …" when an earlier run proposed it (after a re-run without an answer). */
  fromRun?: string | null
}) {
  const phase = actionPhase(action)
  const noun = actionNoun(action.action_id)
  const titleId = `action-title-${action.id}`

  const cardRef = useRef<HTMLElement>(null)
  const progressRef = useRef<HTMLHeadingElement>(null)
  const approveRef = useRef<HTMLButtonElement>(null)
  const blockRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)

  const [openedHash, setOpenedHash] = useState<string | null>(null)
  const [approvalOpen, setApprovalOpen] = useState(false)
  const [decision, setDecision] = useState<'block' | 'cancel' | null>(null)

  const approveFlow = useApproveAndExecute(action.incident_id)
  const executeNow = useExecuteAction(action.incident_id)
  const run = useSingleFlight()

  const openApproval = () => {
    approveFlow.reset()
    setOpenedHash(action.action_hash)
    setApprovalOpen(true)
  }

  const approve = ({ typedTarget, reason }: { typedTarget: string; reason: string }) =>
    run(async () => {
      const result = await approveFlow
        .mutateAsync({
          actionId: action.id,
          payload: { typed_target: typedTarget, reason: reason.trim() },
        })
        .catch(() => null)
      // Approval went through: the dialog's work is done, whether or not the start was accepted.
      if (result) setApprovalOpen(false)
    })

  const execute = () => run(() => executeNow.mutateAsync(action.id).catch(() => undefined))

  // Approved but not started: show why the start failed, from whichever request failed last.
  const executeError =
    phase !== 'approved'
      ? null
      : executeNow.isError
        ? executeNow.error
        : executeNow.isPending
          ? null
          : (approveFlow.data?.executeError ?? null)

  const params = Object.entries(action.params ?? {})
  const canOpenApproval = phase === 'dry_run_done' && dryRunReturned(action)
  const toggleDecision = (next: 'block' | 'cancel') => setDecision((cur) => (cur === next ? null : next))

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

      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <FieldLabel>Rationale</FieldLabel>
          <p className="max-w-prose text-sm wrap-anywhere text-foreground">{action.rationale ?? 'None given.'}</p>
        </div>
        <div className="flex flex-col gap-1">
          <FieldLabel>Expected effect</FieldLabel>
          <p className="max-w-prose text-sm wrap-anywhere text-foreground">
            {action.expected_effect ?? 'None given.'}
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

      <DryRunPanel action={action} />
      <ProgressPanel action={action} headingRef={progressRef} />
      <OutcomePanel action={action} />
      <DecisionRecord action={action} />

      {executeError ? (
        <p role="alert" className="text-sm text-critical-text">
          Approved, but starting the execution failed:{' '}
          <span className="wrap-anywhere">{describeError(executeError)}</span> Nothing retries on its
          own. You can start it again, or cancel it.
        </p>
      ) : null}

      {canOpenApproval || phase === 'approved' || canBlock(action) || canCancel(action) ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-4">
          <div className="flex flex-wrap items-center gap-2">
            {canOpenApproval ? (
              <Button ref={approveRef} type="button" onClick={openApproval}>
                Approve {noun}
              </Button>
            ) : null}
            {phase === 'approved' ? (
              <Button type="button" onClick={execute} disabled={executeNow.isPending}>
                {executeNow.isPending ? 'Starting…' : 'Execute approved action'}
              </Button>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canBlock(action) ? (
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
