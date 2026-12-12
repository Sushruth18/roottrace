import { useState } from 'react'

import { ActionCard } from '@/components/actions/ActionCard'
import { ApprovalDialog } from '@/components/actions/ApprovalDialog'
import { DryRunDiff } from '@/components/actions/DryRunDiff'
import { VerificationPanel } from '@/components/actions/VerificationPanel'
import { StateNote } from '@/components/layout/Section'
import { Skeleton } from '@/components/ui/skeleton'
import { useActions } from '@/lib/queries'
import type { ActionRecord } from '@/types/api'

export function ActionsTab({ incidentId }: { incidentId: string }) {
  const { data: actions, isLoading, isError, error } = useActions(incidentId)
  const [approvingActionId, setApprovingActionId] = useState<string | null>(null)

  if (isLoading) {
    return (
      <div className="grid gap-4">
        <p className="text-sm text-muted-foreground">Loading actions…</p>
        <Skeleton className="h-56 w-full" />
        <Skeleton className="h-44 w-full" />
        <Skeleton className="h-36 w-full" />
      </div>
    )
  }

  if (isError) {
    return (
      <StateNote tone="critical">
        {error instanceof Error ? error.message : 'Remediation actions could not be loaded.'}
      </StateNote>
    )
  }

  if (actions === null || actions === undefined) {
    return (
      <StateNote>The backend does not offer remediation actions yet.</StateNote>
    )
  }

  if (actions.length === 0) {
    return (
      <StateNote>No remediation action has been proposed for this incident yet.</StateNote>
    )
  }

  const approvingAction: ActionRecord | null =
    actions.find((a) => a.id === approvingActionId) ?? null

  return (
    <div className="flex flex-col gap-8">
      {actions.map((action) => (
        <div
          key={action.id}
          className="flex flex-col gap-8 border-t pt-6 first:border-t-0 first:pt-0"
        >
          <ActionCard action={action} onOpenApprove={(a) => setApprovingActionId(a.id)} />
          <DryRunDiff diff={action.dry_run_diff} actionHash={action.action_hash} />
          <VerificationPanel action={action} />
        </div>
      ))}

      <ApprovalDialog
        action={approvingAction}
        open={approvingAction !== null}
        onOpenChange={(open) => {
          if (!open) setApprovingActionId(null)
        }}
      />
    </div>
  )
}
