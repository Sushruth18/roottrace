import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react'
import { CheckIcon, CircleIcon } from 'lucide-react'

import { ConfigMapIdentity, DiffView } from '@/components/actions/DryRunPanel'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { finalLine, reasonGoneSentence } from '@/lib/actionReason'
import { approvalConditions, canApprove } from '@/lib/actionState'
import { describeError } from '@/lib/describeError'
import { actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { ActionRecord } from '@/types/api'

interface ApprovalDialogProps {
  action: ActionRecord
  open: boolean
  /** The action hash the dialog opened on; the gate closes if the action's hash moves from it. */
  openedHash: string | null
  pending: boolean
  error: Error | null
  /** Kept by the card, so closing the dialog does not lose it. The typed target name is not. */
  reason: string
  onReasonChange: (reason: string) => void
  onSubmit: (values: { typedTarget: string; reason: string }) => void
  onClose: () => void
  /** The button that opened the dialog: it gets focus back when the dialog closes. */
  opener: RefObject<HTMLElement | null>
  /** Where focus goes instead, when the dialog closes after a successful approval. */
  focusAfterSuccess: () => HTMLElement | null
  succeeded: boolean
  /** "From the earlier run, started …" when an earlier run proposed the action. */
  fromRun?: string | null
  /** Why the server does not allow the action any more: also while the form is open. */
  held?: string | null
  /** An investigation is running: Re-run is not available until it ends. */
  runInProgress?: boolean
}

export function ApprovalDialog({
  action,
  open,
  openedHash,
  pending,
  error,
  reason,
  onReasonChange,
  onSubmit,
  onClose,
  opener,
  focusAfterSuccess,
  succeeded,
  fromRun = null,
  held = null,
  runInProgress = false,
}: ApprovalDialogProps) {
  const noun = actionNoun(action.action_id)
  const titleRef = useRef<HTMLHeadingElement>(null)
  // Refused for good: nothing typed here can change it, so the form gives way to the server's sentence.
  const gone = reasonGoneSentence(error) ?? (pending ? null : held)
  useEffect(() => {
    if (open && gone) titleRef.current?.focus()
  }, [open, gone])
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // A request in flight cannot be taken back; the dialog stays until it answers.
        if (!next && !pending) onClose()
      }}
    >
      <DialogContent
        data-band="paper"
        className="max-h-[90vh] grid-cols-1 gap-0 overflow-y-auto overscroll-contain rounded-[6px] border-0 p-0 text-base sm:max-w-2xl [&_*]:min-w-0"
        onOpenAutoFocus={(event) => {
          // First focus on the title: a screen reader starts from what this dialog is, and Tab goes on from
          // the top instead of from the diff box half-way down.
          event.preventDefault()
          titleRef.current?.focus()
        }}
        onCloseAutoFocus={(event) => {
          // Radix only refocuses a DialogTrigger, and this dialog is opened by a plain button.
          event.preventDefault()
          // After a success the card brings its progress into view itself (once, and not if the person
          // scrolls first), so this focus must not scroll the page somewhere else.
          const next = (succeeded || gone ? focusAfterSuccess() : null) ?? opener.current
          next?.focus({ preventScroll: succeeded })
        }}
      >
        <DialogHeader data-band="sun" className="gap-2.5 px-7 pt-7 pb-6 max-sm:px-5">
          {fromRun ? (
            <p data-earlier-run="" className="pr-8 text-base font-bold">
              {fromRun}
            </p>
          ) : null}
          <DialogTitle ref={titleRef} tabIndex={-1} className="type-street-heading pr-8 outline-none">
            {gone ? 'Not approved' : `Approve ${noun}`}
          </DialogTitle>
          <DialogDescription role={gone ? 'alert' : undefined} className={cn('text-[17px] leading-normal text-inherit', gone && 'font-bold wrap-anywhere')}>
            {gone ?? (action.action_id === 'revert_configmap'
              ? 'Approving starts the action immediately. It will restore the displayed values, restart the Deployment and verify recovery.'
              : 'This approves the exact action below and starts it straight away. The approval is a signed token bound to the dry-run result; the executor accepts nothing else.')}
          </DialogDescription>
        </DialogHeader>
        {open && gone ? (
          <div className="grid justify-items-start gap-6 px-7 pt-6 pb-7 text-[17px] leading-normal max-sm:px-5">
            <p>{finalLine(runInProgress)}</p>
            <Button type="button" variant="solid" size="street" onClick={onClose}>
              Close
            </Button>
          </div>
        ) : open ? (
          <ApprovalForm
            action={action}
            openedHash={openedHash}
            pending={pending}
            error={error}
            reason={reason}
            onReasonChange={onReasonChange}
            onSubmit={onSubmit}
            onClose={onClose}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function ApprovalForm({
  action,
  openedHash,
  pending,
  error,
  reason,
  onReasonChange,
  onSubmit,
  onClose,
}: Pick<
  ApprovalDialogProps,
  'action' | 'openedHash' | 'pending' | 'error' | 'reason' | 'onReasonChange' | 'onSubmit' | 'onClose'
>) {
  // State lives here, so every opening starts with an empty target name.
  const [typedTarget, setTypedTarget] = useState('')
  const noun = actionNoun(action.action_id)

  const conditions = approvalConditions({ action, openedHash, typedTarget, reason })
  const ready = canApprove(conditions)
  const missing = conditions.filter((c) => !c.met)
  const configMap = action.action_id === 'revert_configmap'
  const params = configMap ? [] : Object.entries(action.params ?? {})

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!ready || pending) return
    onSubmit({ typedTarget, reason })
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-6 px-7 pt-6 pb-7 max-sm:px-5">
      <section className="grid gap-3" aria-label="Action to approve">
        <p className="type-street-part wrap-anywhere">
          {configMap ? 'Revert ConfigMap' : `${capitalize(humanize(action.action_id))} on ${action.target}`}
        </p>
        {configMap ? <ConfigMapIdentity action={action} /> : null}
        <p>
          {capitalize(action.risk)} risk
          {params.length > 0
            ? `, parameters ${params.map(([k, v]) => `${k} ${String(v)}`).join(', ')}`
            : ', no parameters'}
        </p>
        <DiffView action={action} />
      </section>

      <div className="grid gap-2">
        <Label className="text-[17px]" htmlFor={`approve-target-${action.id}`}>
          {configMap ? `Type the service name “${action.target}” to confirm` : 'Type the target name to confirm'}
        </Label>
        <Input
          id={`approve-target-${action.id}`}
          className="h-11.5 rounded-chip border-2 font-mono text-[17px]"
          placeholder="Service name"
          value={typedTarget}
          onChange={(e) => setTypedTarget(e.target.value)}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          disabled={pending}
        />
      </div>

      <div className="grid gap-2">
        <Label className="text-[17px]" htmlFor={`approve-reason-${action.id}`}>Reason for approving (required)</Label>
        <Textarea
          id={`approve-reason-${action.id}`}
          className="rounded-chip border-2 text-[17px]"
          value={reason}
          onChange={(e) => onReasonChange(e.target.value)}
          disabled={pending}
        />
      </div>

      {missing.length > 0 ? (
        <ul aria-label="Still needed before you can approve" className="grid gap-1 text-base">
          {missing.map((c) => (
            <li key={c.id} className="flex items-center gap-2">
              <CircleIcon aria-hidden="true" className="size-3.5 shrink-0" />
              {c.label}
            </li>
          ))}
        </ul>
      ) : (
        <p className="flex items-center gap-2 text-base font-bold">
          <CheckIcon aria-hidden="true" className="size-4 shrink-0" />
          Everything needed is in place.
        </p>
      )}

      {error ? (
        <p role="alert" className="text-base font-bold text-critical-text">
          {describeError(error)}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="solid" size="street" disabled={!ready || pending}>
          {pending ? 'Approving…' : `Approve ${noun}`}
        </Button>
        <Button type="button" variant="band" size="street" onClick={onClose} disabled={pending}>
          Don&apos;t approve
        </Button>
      </div>
    </form>
  )
}
