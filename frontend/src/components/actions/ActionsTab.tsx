import { ActionCard } from '@/components/actions/ActionCard'
import { NoActionNote } from '@/components/actions/NoActionNote'
import { StateNote } from '@/components/layout/Section'
import { Skeleton } from '@/components/ui/skeleton'
import { useActions, useIncident, useInvestigation } from '@/lib/queries'

export function ActionsTab({ incidentId }: { incidentId: string }) {
  const { data: actions, isLoading, isError, error } = useActions(incidentId)
  const incident = useIncident(incidentId)
  const investigation = useInvestigation(incident.data?.latest_investigation?.id ?? '')

  if (isLoading) {
    return (
      <div className="grid gap-4">
        <p className="text-sm text-muted-foreground">Loading actions…</p>
        <Skeleton className="h-56 w-full" />
        <Skeleton className="h-44 w-full" />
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
    return <StateNote>The backend does not offer remediation actions yet.</StateNote>
  }

  if (actions.length === 0) {
    return <NoActionNote incidentId={incidentId} />
  }

  return (
    <div className="flex flex-col gap-8">
      {actions.map((action) => (
        <div key={action.id} className="border-t pt-6 first:border-t-0 first:pt-0">
          <ActionCard action={action} writtenBy={investigation.data?.model ?? null} />
        </div>
      ))}
    </div>
  )
}
