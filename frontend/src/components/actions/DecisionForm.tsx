import { type FormEvent, type RefObject } from 'react'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { describeError } from '@/lib/describeError'
import { useDraft } from '@/lib/drafts'
import { useDecideAction } from '@/lib/queries'
import { useSingleFlight } from '@/lib/useSingleFlight'
import type { ActionRecord } from '@/types/api'

const COPY = {
  block: { label: 'Reason to block this action (required)', confirm: 'Confirm block' },
  cancel: { label: 'Reason to cancel this action (required)', confirm: 'Confirm cancel' },
} as const

/** Block or cancel: the reason is required, and one click sends one request. */
export function DecisionForm({
  action,
  decision,
  onClose,
  onSent,
  opener,
}: {
  action: ActionRecord
  decision: 'block' | 'cancel'
  onClose: () => void
  /** The server took the decision. */
  onSent: () => void
  /** The button that opened the form: it gets focus back on Back. */
  opener: RefObject<HTMLButtonElement | null>
}) {
  const [reason, setReason] = useDraft(`${decision} ${action.id}`)
  const decide = useDecideAction(action.incident_id)
  const run = useSingleFlight()
  const inputId = `decision-reason-${action.id}`
  const ready = reason.trim().length > 0

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!ready) return
    void run(() =>
      decide
        .mutateAsync({ actionId: action.id, payload: { decision, reason: reason.trim() } })
        .then(() => {
          setReason('')
          onSent()
          onClose()
        })
        .catch(() => undefined),
    )
  }

  const back = () => {
    onClose()
    opener.current?.focus()
  }

  return (
    <form onSubmit={submit} className="grid max-w-[46rem] gap-4 border-t-3 border-current pt-4">
      <div className="grid gap-2">
        <Label htmlFor={inputId} className="text-base">{COPY[decision].label}</Label>
        <Textarea
          id={inputId}
          className="text-base"
          autoFocus
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          aria-describedby={decide.isError ? `${inputId}-error` : undefined}
        />
      </div>
      {decide.isError ? (
        <p id={`${inputId}-error`} role="alert" className="text-base font-bold text-critical-text">
          {describeError(decide.error)}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="submit"
          size="street"
          variant={decision === 'block' ? 'destructive' : 'line'}
          disabled={!ready || decide.isPending}
        >
          {decide.isPending ? 'Sending…' : COPY[decision].confirm}
        </Button>
        <Button type="button" variant="band" size="street" onClick={back} disabled={decide.isPending}>
          Back
        </Button>
      </div>
    </form>
  )
}
