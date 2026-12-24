import { useRef, useState, type FormEvent, type RefObject } from 'react'
import { CheckIcon, CircleIcon } from 'lucide-react'

import { DiffView } from '@/components/actions/DryRunPanel'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { approvalConditions, canApprove } from '@/lib/actionState'
import { describeError } from '@/lib/describeError'
import { actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import type { ActionRecord } from '@/types/api'

interface ApprovalDialogProps {
  action: ActionRecord
  open: boolean
  /** The action hash the dialog opened on; the gate closes if the action's hash moves from it. */
  openedHash: string | null
  pending: boolean
  error: Error | null
  onSubmit: (values: { typedTarget: string; reason: string }) => void
  onClose: () => void
  /** The button that opened the dialog: it gets focus back when the dialog closes. */
  opener: RefObject<HTMLElement | null>
  /** Where focus goes instead, when the dialog closes after a successful approval. */
  focusAfterSuccess: () => HTMLElement | null
  succeeded: boolean
  /** "From the earlier run, started …" when an earlier run proposed the action. */
  fromRun?: string | null
}

export function ApprovalDialog({
  action,
  open,
  openedHash,
  pending,
  error,
  onSubmit,
  onClose,
  opener,
  focusAfterSuccess,
  succeeded,
  fromRun = null,
}: ApprovalDialogProps) {
  const noun = actionNoun(action.action_id)
  const titleRef = useRef<HTMLHeadingElement>(null)
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // A request in flight cannot be taken back; the dialog stays until it answers.
        if (!next && !pending) onClose()
      }}
    >
      <DialogContent
        className="max-h-[90vh] grid-cols-1 overflow-y-auto overscroll-contain sm:max-w-xl [&_*]:min-w-0"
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
          const next = (succeeded ? focusAfterSuccess() : null) ?? opener.current
          next?.focus({ preventScroll: succeeded })
        }}
      >
        <DialogHeader>
          {fromRun ? (
            <p data-earlier-run="" className="text-[13px] font-bold text-ink">
              {fromRun}
            </p>
          ) : null}
          <DialogTitle ref={titleRef} tabIndex={-1} className="outline-none">
            Approve {noun}
          </DialogTitle>
          <DialogDescription>
            This approves the exact action below and starts it straight away. The approval is a
            signed token bound to the dry-run result; the executor accepts nothing else.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <ApprovalForm
            action={action}
            openedHash={openedHash}
            pending={pending}
            error={error}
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
  onSubmit,
  onClose,
}: Pick<ApprovalDialogProps, 'action' | 'openedHash' | 'pending' | 'error' | 'onSubmit' | 'onClose'>) {
  // State lives here, so every opening starts empty.
  const [typedTarget, setTypedTarget] = useState('')
  const [reason, setReason] = useState('')
  const noun = actionNoun(action.action_id)

  const conditions = approvalConditions({ action, openedHash, typedTarget, reason })
  const ready = canApprove(conditions)
  const missing = conditions.filter((c) => !c.met)
  const params = Object.entries(action.params ?? {})

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!ready || pending) return
    onSubmit({ typedTarget, reason })
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-5">
      <section className="grid gap-2 border-y py-4 text-sm" aria-label="Action to approve">
        <p className="font-bold text-foreground">
          {capitalize(humanize(action.action_id))} on {action.target}
        </p>
        <p className="text-muted-foreground">
          {capitalize(action.risk)} risk
          {params.length > 0
            ? `, parameters ${params.map(([k, v]) => `${k} ${String(v)}`).join(', ')}`
            : ', no parameters'}
        </p>
        <DiffView action={action} />
      </section>

      <div className="grid gap-2">
        <Label htmlFor={`approve-target-${action.id}`}>Type the target name to confirm</Label>
        <Input
          id={`approve-target-${action.id}`}
          className="font-mono"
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
        <Label htmlFor={`approve-reason-${action.id}`}>Reason for approving (required)</Label>
        <Textarea
          id={`approve-reason-${action.id}`}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          disabled={pending}
        />
      </div>

      {missing.length > 0 ? (
        <ul aria-label="Still needed before you can approve" className="grid gap-1 text-sm text-muted-foreground">
          {missing.map((c) => (
            <li key={c.id} className="flex items-center gap-2">
              <CircleIcon aria-hidden="true" className="size-3.5 shrink-0" />
              {c.label}
            </li>
          ))}
        </ul>
      ) : (
        <p className="flex items-center gap-2 text-sm text-foreground">
          <CheckIcon aria-hidden="true" className="size-4 shrink-0" />
          Everything needed is in place.
        </p>
      )}

      {error ? (
        <p role="alert" className="text-sm text-critical-text">
          {describeError(error)}
        </p>
      ) : null}

      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose} disabled={pending}>
          Don&apos;t approve
        </Button>
        <Button type="submit" disabled={!ready || pending}>
          {pending ? 'Approving…' : `Approve ${noun}`}
        </Button>
      </DialogFooter>
    </form>
  )
}
