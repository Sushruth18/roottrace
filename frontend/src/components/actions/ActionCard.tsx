import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import { ApiError } from '@/lib/api'
import { useDecideAction, useDryRunAction } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type { ActionRecord, ActionStatus, Risk } from '@/types/api'

const STATUS_STYLES: Record<ActionStatus, string> = {
  proposed: 'border-warning/50 bg-warning/10 text-warning',
  dry_run_done: 'border-primary/50 bg-primary/10 text-primary',
  approved: 'border-primary/50 bg-primary/10 text-primary',
  executing: 'border-primary/50 bg-primary/10 text-primary',
  executed: 'border-primary/50 bg-primary/10 text-primary',
  verified: 'border-healthy/50 bg-healthy/10 text-healthy',
  blocked: 'border-critical/50 bg-critical/10 text-critical',
  failed: 'border-critical/50 bg-critical/10 text-critical',
  verification_failed: 'border-critical/50 bg-critical/10 text-critical',
  cancelled: 'border-border bg-muted text-muted-foreground',
}

const RISK_STYLES: Record<Risk, string> = {
  low: 'border-primary/40 text-primary',
  medium: 'border-warning/50 text-warning',
  high: 'border-critical/50 text-critical',
}

function formatUtcTimestamp(iso: string | null): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

interface ActionCardProps {
  action: ActionRecord
  onOpenApprove: (action: ActionRecord) => void
}

export function ActionCard({ action, onOpenApprove }: ActionCardProps) {
  const [pendingDecision, setPendingDecision] = useState<'block' | 'cancel' | null>(null)
  const [decisionReason, setDecisionReason] = useState('')

  const dryRunMutation = useDryRunAction(action.incident_id)
  const decideMutation = useDecideAction(action.incident_id)

  const isBusy = dryRunMutation.isPending || decideMutation.isPending
  const canDryRun = action.status === 'proposed'
  const canApprove = action.status === 'dry_run_done'
  const canBlockOrCancel = action.status === 'proposed' || action.status === 'dry_run_done'

  const paramEntries = Object.entries(action.params ?? {})

  const handleDryRun = async () => {
    try {
      const updated = await dryRunMutation.mutateAsync(action.id)
      toast.success(`Dry run complete for ${updated.action_id} on ${updated.target}`)
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('Dry-run endpoint is not yet available on backend')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.error(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : 'Dry run failed')
      }
    }
  }

  const handleReasonSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!pendingDecision || !decisionReason.trim()) return

    try {
      const updated = await decideMutation.mutateAsync({
        actionId: action.id,
        payload: { decision: pendingDecision, reason: decisionReason.trim() },
      })
      toast.success(`Action ${updated.action_id} marked ${updated.status}`)
      setPendingDecision(null)
      setDecisionReason('')
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('Action decision endpoint is not yet available on backend')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.error(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : `Failed to ${pendingDecision} action`)
      }
    }
  }

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle className="font-mono text-sm font-medium text-foreground">
              {action.action_id}
            </CardTitle>
            <Badge variant="outline" className="font-mono text-xs text-primary">
              target: {action.target}
            </Badge>
            <Badge variant="outline" className={cn('capitalize', RISK_STYLES[action.risk])}>
              risk: {action.risk}
            </Badge>
          </div>
          <Badge variant="outline" className={cn('font-mono text-xs', STATUS_STYLES[action.status])}>
            {action.status}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-4">
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2 rounded-lg border bg-background p-4">
            <p className="text-xs font-medium text-muted-foreground">Rationale</p>
            <p className="text-sm text-foreground">{action.rationale ?? '—'}</p>
          </div>
          <div className="space-y-2 rounded-lg border bg-background p-4">
            <p className="text-xs font-medium text-muted-foreground">Expected effect</p>
            <p className="text-sm text-foreground">{action.expected_effect ?? '—'}</p>
          </div>
        </div>

        {paramEntries.length > 0 ? (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">Parameters</p>
            <div className="flex flex-wrap gap-2 rounded-lg border bg-background p-4">
              {paramEntries.map(([key, value]) => (
                <Badge key={key} variant="outline" className="font-mono text-xs text-muted-foreground">
                  {key}: {String(value)}
                </Badge>
              ))}
            </div>
          </div>
        ) : null}

        {action.latest_approval ? (
          <div className="space-y-2 rounded-lg border bg-background p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-foreground">
                Latest approval decision:{' '}
                <span className="font-mono text-primary">{action.latest_approval.decision}</span>
              </span>
              {action.latest_approval.expires_at ? (
                <span className="font-mono text-muted-foreground">
                  expires {formatUtcTimestamp(action.latest_approval.expires_at)}
                </span>
              ) : null}
            </div>
            {action.latest_approval.typed_target ? (
              <p className="font-mono text-muted-foreground">
                typed_target: {action.latest_approval.typed_target}
              </p>
            ) : null}
            {action.latest_approval.reason ? (
              <p className="text-sm text-foreground">{action.latest_approval.reason}</p>
            ) : null}
          </div>
        ) : null}

        {pendingDecision ? (
          <form onSubmit={handleReasonSubmit} className="grid gap-4 rounded-lg border bg-background p-4">
            <div className="grid gap-2">
              <Label htmlFor={`action-reason-${action.id}`} className="capitalize">
                Reason to {pendingDecision} (required)
              </Label>
              <Textarea
                id={`action-reason-${action.id}`}
                placeholder={`Explain why you are ${pendingDecision}ing this action...`}
                value={decisionReason}
                onChange={(e) => setDecisionReason(e.target.value)}
                required
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setPendingDecision(null)
                  setDecisionReason('')
                }}
                disabled={isBusy}
              >
                Dismiss
              </Button>
              <Button
                type="submit"
                size="sm"
                variant={pendingDecision === 'block' ? 'destructive' : 'secondary'}
                disabled={!decisionReason.trim() || isBusy}
                className="capitalize"
              >
                Confirm {pendingDecision}
              </Button>
            </div>
          </form>
        ) : null}

        <Separator />

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {canDryRun ? (
              <Button type="button" onClick={handleDryRun} disabled={isBusy}>
                {dryRunMutation.isPending ? 'Running dry run...' : 'Run Dry Run'}
              </Button>
            ) : null}

            {canApprove ? (
              <Button type="button" onClick={() => onOpenApprove(action)} disabled={isBusy}>
                Approve &amp; Execute
              </Button>
            ) : null}

            {!canDryRun && !canApprove ? (
              <Button type="button" variant="outline" disabled>
                Status: {action.status}
              </Button>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={!canBlockOrCancel || isBusy}
              onClick={() => {
                setPendingDecision('block')
                setDecisionReason('')
              }}
            >
              Block
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={!canBlockOrCancel || isBusy}
              onClick={() => {
                setPendingDecision('cancel')
                setDecisionReason('')
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
