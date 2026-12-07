import { useState } from 'react'

import { ActionCard } from '@/components/actions/ActionCard'
import { ApprovalDialog } from '@/components/actions/ApprovalDialog'
import { DryRunDiff } from '@/components/actions/DryRunDiff'
import { VerificationPanel } from '@/components/actions/VerificationPanel'
import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { useActions } from '@/lib/queries'
import type { ActionRecord } from '@/types/api'

export function ActionsTab({ incidentId }: { incidentId: string }) {
  const { data: actions, isLoading, isError, error } = useActions(incidentId)
  const [approvingActionId, setApprovingActionId] = useState<string | null>(null)

  if (isLoading) {
    return (
      <div className="grid gap-4">
        <Skeleton className="h-56 w-full" />
        <Skeleton className="h-44 w-full" />
        <Skeleton className="h-36 w-full" />
      </div>
    )
  }

  if (isError) {
    return (
      <Card>
        <CardContent className="p-6 text-sm text-critical">
          {error instanceof Error ? error.message : 'Failed to load remediation actions.'}
        </CardContent>
      </Card>
    )
  }

  if (actions === null || actions === undefined) {
    return (
      <Card>
        <CardContent className="p-6 text-sm text-muted-foreground">
          Remediation actions endpoint is not yet available on backend.
        </CardContent>
      </Card>
    )
  }

  if (actions.length === 0) {
    return (
      <Card>
        <CardContent className="p-6 text-sm text-muted-foreground">
          No remediation actions proposed for this incident yet.
        </CardContent>
      </Card>
    )
  }

  const approvingAction: ActionRecord | null =
    actions.find((a) => a.id === approvingActionId) ?? null

  return (
    <div className="grid gap-4">
      {actions.map((action) => (
        <div key={action.id} className="grid gap-4">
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
