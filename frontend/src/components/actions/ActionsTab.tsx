import { ActionCard } from '@/components/actions/ActionCard'
import { NoActionNote } from '@/components/actions/NoActionNote'
import { RefreshFailed, StateNote } from '@/components/layout/Section'
import { Skeleton } from '@/components/ui/skeleton'
import { hypothesisHoldLine } from '@/lib/actionPolicy'
import { firstAlertAt } from '@/lib/actionStory'
import { runLabelFor, type EarlierRuns } from '@/lib/earlierAnswer'
import { peopleById } from '@/lib/people'
import { useActions, useIncident, useInvestigation } from '@/lib/queries'

export function ActionsTab({
  incidentId,
  earlierRuns = null,
}: {
  incidentId: string
  /** Set after a re-run ended without an answer: an action an earlier run proposed says so. */
  earlierRuns?: EarlierRuns | null
}) {
  const { data: actions, isLoading, isError, error, refetch } = useActions(incidentId)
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

  const message = error instanceof Error ? error.message : 'Remediation actions could not be loaded.'
  // Only a first load that failed has nothing to show; a failed refresh keeps the cards it has.
  if (isError && actions === undefined) {
    return <StateNote tone="critical">{message}</StateNote>
  }

  if (actions === null || actions === undefined) {
    return <StateNote>The backend does not offer remediation actions yet.</StateNote>
  }

  if (actions.length === 0) {
    return <NoActionNote incidentId={incidentId} />
  }

  // The API names a person only on a review; an approval by the same person is matched by user id.
  const people = peopleById([investigation.data, earlierRuns?.earlier])
  // A replay's alerts are from the captured bundle, its action ran now: the time between them means nothing.
  const firstAlert = investigation.data?.mode === 'bundle' ? null : firstAlertAt(incident.data?.alerts)
  const hypotheses = [...(investigation.data?.hypotheses ?? []), ...(earlierRuns?.earlier?.hypotheses ?? [])]
  /** Before approval, a hypothesis the server's policy refuses holds its action: the card says why. */
  const holdLine = (action: (typeof actions)[number]) => {
    if (action.status !== 'proposed' && action.status !== 'dry_run_done') return null
    const hypothesis = hypotheses.find((h) => h.id === action.hypothesis_id)
    return hypothesis ? hypothesisHoldLine(hypothesis, action.target) : null
  }

  return (
    <div className="flex flex-col gap-8">
      {isError ? <RefreshFailed what="actions" error={error} onRetry={() => void refetch()} /> : null}
      {actions.map((action) => {
        const fromRun = runLabelFor(earlierRuns, action.investigation_id)
        // An earlier run's action was written by that run's model, not the latest one's.
        const writtenBy =
          fromRun && action.investigation_id === earlierRuns?.earlier?.id
            ? (earlierRuns.earlier.model ?? null)
            : fromRun
              ? null
              : (investigation.data?.model ?? null)
        return (
          <div key={action.id} className="border-t pt-6 first:border-t-0 first:pt-0">
            <ActionCard
              action={action}
              writtenBy={writtenBy}
              fromRun={fromRun}
              people={people}
              firstAlertAt={firstAlert}
              heldBecause={holdLine(action)}
            />
          </div>
        )
      })}
    </div>
  )
}
