import type { ReactNode } from 'react'

import { ActionCard } from '@/components/actions/ActionCard'
import { NoActionNote } from '@/components/actions/NoActionNote'
import { RefreshFailed, StateNote } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Skeleton } from '@/components/ui/skeleton'
import { hypothesisHoldLine } from '@/lib/actionPolicy'
import { actionsInOrder } from '@/lib/actionSteps'
import { firstAlertAt } from '@/lib/actionStory'
import { runLabelFor, type EarlierRuns } from '@/lib/earlierAnswer'
import { peopleById } from '@/lib/people'
import { useActions, useIncident, useInvestigation } from '@/lib/queries'
import { useFreshFixes, type FreshFixes } from '@/lib/useFreshFixes'

/** The tab while there is no action to show. */
function Empty({ children }: { children: ReactNode }) {
  return (
    <Band tone="paper" className="flex-1">
      <StreetColumn className="flex flex-col gap-4 pt-13 pb-15 max-[901px]:pt-10 max-[901px]:pb-12">
        <h2 className="type-street-heading">Actions</h2>
        {children}
      </StreetColumn>
    </Band>
  )
}

export function ActionsTab({
  incidentId,
  earlierRuns = null,
  freshFixes,
}: {
  incidentId: string
  /** Set after a re-run ended without an answer: an action an earlier run proposed says so. */
  earlierRuns?: EarlierRuns | null
  /** From the page, which stays open while this tab is not: a result that arrived meanwhile still plays once here. */
  freshFixes?: FreshFixes
}) {
  const { data: actions, isLoading, isError, error, refetch } = useActions(incidentId)
  const seenHere = useFreshFixes(actions)
  const { isFresh, shown } = freshFixes ?? seenHere
  const incident = useIncident(incidentId)
  const investigation = useInvestigation(incident.data?.latest_investigation?.id ?? '')

  if (isLoading) {
    return (
      <Empty>
        <p className="text-[18px]">Loading actions…</p>
        <Skeleton className="h-44 w-full" />
      </Empty>
    )
  }

  const message = error instanceof Error ? error.message : 'Remediation actions could not be loaded.'
  // Only a first load that failed has nothing to show; a failed refresh keeps the cards it has.
  if (isError && actions === undefined) {
    return (
      <Empty>
        <StateNote tone="critical" className="py-0 text-[18px]">
          {message}
        </StateNote>
      </Empty>
    )
  }

  if (actions === null || actions === undefined) {
    return (
      <Empty>
        <StateNote className="py-0 text-[18px]">The backend does not offer remediation actions yet.</StateNote>
      </Empty>
    )
  }

  if (actions.length === 0) {
    return (
      <Empty>
        <NoActionNote incidentId={incidentId} />
      </Empty>
    )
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
    <div className="flex flex-1 flex-col">
      {isError ? (
        <Band tone="paper">
          <StreetColumn className="py-5">
            <RefreshFailed what="actions" error={error} onRetry={() => void refetch()} />
          </StreetColumn>
        </Band>
      ) : null}
      {actionsInOrder(actions).map((action) => {
        const fromRun = runLabelFor(earlierRuns, action.investigation_id)
        // An earlier run's action was written by that run's model, not the latest one's.
        const writtenBy =
          fromRun && action.investigation_id === earlierRuns?.earlier?.id
            ? (earlierRuns.earlier.model ?? null)
            : fromRun
              ? null
              : (investigation.data?.model ?? null)
        return (
          // Each action opens with its own band; the ground line ends the one before it.
          <div key={action.id} className="border-t-6 border-edge first-of-type:border-t-0 last:flex-1 last:bg-paper">
            <ActionCard
              action={action}
              writtenBy={writtenBy}
              fromRun={fromRun}
              people={people}
              firstAlertAt={firstAlert}
              incidentClosed={incident.data?.incident.status === 'resolved'}
              heldBecause={holdLine(action)}
              fresh={isFresh(action.id)}
              onResultShown={() => shown(action.id)}
            />
          </div>
        )
      })}
    </div>
  )
}
