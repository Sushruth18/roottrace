import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { FieldLabel } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { ApiError } from '@/lib/api'
import { useDecideAction, useDryRunAction } from '@/lib/queries'
import {
  ACTION_STATUS_STYLES,
  actionNoun,
  capitalize,
  formatUtcTimestamp,
  humanize,
} from '@/lib/statusStyles'
import type { ActionRecord, Risk } from '@/types/api'

const RISK_STYLES: Record<Risk, string> = {
  low: 'border-rule text-foreground',
  medium: 'border-warning text-warning',
  high: 'border-critical text-critical',
}

const DECISION_WORDS = {
  block: { doing: 'blocking', done: 'blocked' },
  cancel: { doing: 'cancelling', done: 'cancelled' },
} as const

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
      toast.success(`Dry-run finished for ${humanize(updated.action_id)} on ${updated.target}`)
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('The backend does not offer dry-runs yet')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.error(err.message)
      } else {
        toast.error(err instanceof Error ? err.message : 'The dry-run failed')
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
      toast.success(`${capitalize(humanize(updated.action_id))} is now ${humanize(updated.status)}`)
      setPendingDecision(null)
      setDecisionReason('')
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        toast.info('The backend does not accept action decisions yet')
      } else if (err instanceof ApiError && err.status === 409) {
        toast.error(err.message)
      } else {
        toast.error(
          err instanceof Error
            ? err.message
            : `The action was not ${DECISION_WORDS[pendingDecision].done}`,
        )
      }
    }
  }

  const noun = actionNoun(action.action_id)

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h2 className="text-xl font-bold text-foreground">
            {capitalize(humanize(action.action_id))} on {action.target}
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className={ACTION_STATUS_STYLES[action.status]}>
              {capitalize(humanize(action.status))}
            </Badge>
            <Badge variant="outline" className={RISK_STYLES[action.risk]}>
              {capitalize(action.risk)} risk
            </Badge>
          </div>
        </div>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <FieldLabel>Rationale</FieldLabel>
          <p className="max-w-prose text-sm text-foreground">{action.rationale ?? '—'}</p>
        </div>
        <div className="flex flex-col gap-1">
          <FieldLabel>Expected effect</FieldLabel>
          <p className="max-w-prose text-sm text-foreground">{action.expected_effect ?? '—'}</p>
        </div>
      </div>

      {paramEntries.length > 0 ? (
        <div className="flex flex-col gap-2">
          <FieldLabel>Parameters</FieldLabel>
          <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
            {paramEntries.map(([key, value]) => (
              <div key={key}>
                <dt className="text-xs text-muted-foreground">{humanize(key)}</dt>
                <dd className="text-foreground">{String(value)}</dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}

      {action.latest_approval ? (
        <div className="flex flex-col gap-1 border-l-2 border-ink-muted pl-4 text-sm">
          <p className="text-foreground">
            Latest decision:{' '}
            <span className="font-bold">{humanize(action.latest_approval.decision)}</span>
          </p>
          {action.latest_approval.expires_at ? (
            <p className="text-xs text-muted-foreground">
              Expires {formatUtcTimestamp(action.latest_approval.expires_at)}
            </p>
          ) : null}
          {action.latest_approval.typed_target ? (
            <p className="text-muted-foreground">
              Typed target: {action.latest_approval.typed_target}
            </p>
          ) : null}
          {action.latest_approval.reason ? (
            <p className="max-w-prose text-foreground">{action.latest_approval.reason}</p>
          ) : null}
        </div>
      ) : null}

      {pendingDecision ? (
        <form
          onSubmit={handleReasonSubmit}
          className="grid gap-4 border-l-2 border-ink-muted pl-4"
        >
          <div className="grid gap-2">
            <Label htmlFor={`action-reason-${action.id}`}>
              Reason to {pendingDecision} this action (required)
            </Label>
            <Textarea
              id={`action-reason-${action.id}`}
              placeholder={`Explain why you are ${DECISION_WORDS[pendingDecision].doing} this action`}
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
              Back
            </Button>
            <Button
              type="submit"
              size="sm"
              variant={pendingDecision === 'block' ? 'destructive' : 'secondary'}
              disabled={!decisionReason.trim() || isBusy}
            >
              {pendingDecision === 'block' ? 'Block action' : 'Cancel action'}
            </Button>
          </div>
        </form>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-4">
        <div className="flex flex-wrap items-center gap-2">
          {canDryRun ? (
            <Button type="button" onClick={handleDryRun} disabled={isBusy}>
              {dryRunMutation.isPending ? 'Running dry-run…' : 'Request dry-run'}
            </Button>
          ) : null}

          {canApprove ? (
            <Button type="button" onClick={() => onOpenApprove(action)} disabled={isBusy}>
              Approve {noun}
            </Button>
          ) : null}

          {!canDryRun && !canApprove ? (
            <span className="text-sm text-muted-foreground">
              Nothing to do here while the action is {humanize(action.status)}.
            </span>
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
            Block action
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
            Cancel action
          </Button>
        </div>
      </div>
    </div>
  )
}
