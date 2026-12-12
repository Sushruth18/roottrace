import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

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
import { ApiError } from '@/lib/api'
import { useDecideAction } from '@/lib/queries'
import { actionNoun, capitalize, humanize } from '@/lib/statusStyles'
import type { ActionRecord } from '@/types/api'

interface ApprovalDialogProps {
  action: ActionRecord | null
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ApprovalDialog({ action, open, onOpenChange }: ApprovalDialogProps) {
  const [typedTarget, setTypedTarget] = useState('')
  const [reason, setReason] = useState('')
  const decideMutation = useDecideAction(action?.incident_id ?? '')

  const handleOpenChange = (nextOpen: boolean) => {
    setTypedTarget('')
    setReason('')
    onOpenChange(nextOpen)
  }

  const targetMatches = Boolean(action && typedTarget.trim() === action.target)
  const canSubmit = Boolean(action && action.action_hash && targetMatches && !decideMutation.isPending)

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!action || !canSubmit) return

    try {
      const updated = await decideMutation.mutateAsync({
        actionId: action.id,
        payload: {
          decision: 'approve',
          typed_target: typedTarget.trim(),
          reason: reason.trim() || null,
        },
      })
      toast.success(
        `${capitalize(actionNoun(updated.action_id))} approved, now ${humanize(updated.status)}`,
      )
      handleOpenChange(false)
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('The backend does not accept approvals yet')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.error(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : 'The action was not approved')
      }
    }
  }

  const noun = action ? actionNoun(action.action_id) : 'action'

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Approve {noun}</DialogTitle>
          <DialogDescription>
            Approving issues a signed token bound to this exact action; the executor accepts
            nothing else. Type the target service name to continue.
          </DialogDescription>
        </DialogHeader>

        {action ? (
          <form onSubmit={handleSubmit} className="grid gap-4">
            <dl className="grid gap-2 border-y py-4 text-sm">
              <div className="flex flex-wrap gap-x-2">
                <dt className="text-muted-foreground">Action</dt>
                <dd className="text-foreground">
                  {capitalize(humanize(action.action_id))} on {action.target}, {action.risk} risk
                </dd>
              </div>
              <div className="flex flex-wrap gap-x-2">
                <dt className="text-muted-foreground">Action hash</dt>
                <dd className="break-all text-foreground">{action.action_hash ?? 'not issued'}</dd>
              </div>
            </dl>

            <div className="grid gap-2">
              <Label htmlFor="approve-typed-target">
                Type <span className="font-bold">{action.target}</span> to confirm the target
              </Label>
              <Input
                id="approve-typed-target"
                placeholder={action.target}
                value={typedTarget}
                onChange={(e) => setTypedTarget(e.target.value)}
                autoComplete="off"
                required
              />
            </div>

            <div className="grid gap-2">
              <Label htmlFor="approve-reason">Reason (optional)</Label>
              <Textarea
                id="approve-reason"
                placeholder="Confirmed JPY rounding regression in payment 1.5.0; approving rollback."
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="ghost"
                onClick={() => handleOpenChange(false)}
                disabled={decideMutation.isPending}
              >
                Don&apos;t approve
              </Button>
              <Button type="submit" disabled={!canSubmit}>
                {decideMutation.isPending ? 'Approving…' : `Approve ${noun}`}
              </Button>
            </DialogFooter>
          </form>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
