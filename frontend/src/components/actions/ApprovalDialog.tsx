import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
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
      toast.success(`Action ${updated.action_id} approved (${updated.status})`)
      handleOpenChange(false)
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('Approval endpoint is not yet available on backend')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.error(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : 'Failed to approve action')
      }
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Approve remediation action</DialogTitle>
          <DialogDescription>
            Human approval issues a bound HMAC token for the executor. Type the exact target
            service name to proceed.
          </DialogDescription>
        </DialogHeader>

        {action ? (
          <form onSubmit={handleSubmit} className="grid gap-4">
            <div className="flex flex-col gap-2 rounded-lg border bg-background p-4 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline" className="font-mono text-foreground">
                  {action.action_id}
                </Badge>
                <Badge variant="outline" className="font-mono text-primary">
                  target: {action.target}
                </Badge>
                <Badge variant="outline" className="capitalize text-warning">
                  risk: {action.risk}
                </Badge>
              </div>
              <p className="font-mono break-all text-muted-foreground">
                hash: {action.action_hash ?? '—'}
              </p>
            </div>

            <div className="grid gap-2">
              <Label htmlFor="approve-typed-target">
                Type target service (<span className="font-mono text-primary">{action.target}</span>)
              </Label>
              <Input
                id="approve-typed-target"
                placeholder={action.target}
                value={typedTarget}
                onChange={(e) => setTypedTarget(e.target.value)}
                className="font-mono"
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
                Cancel
              </Button>
              <Button type="submit" disabled={!canSubmit}>
                {decideMutation.isPending ? 'Approving...' : 'Confirm & Approve'}
              </Button>
            </DialogFooter>
          </form>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
