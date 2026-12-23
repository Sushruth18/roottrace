import type { MouseEvent } from 'react'

import { Tile } from '@/components/incident/Tile'
import { StateNote } from '@/components/layout/Section'
import { ActionStatusBadge } from '@/components/actions/ActionStatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { runLabelFor, type EarlierRuns } from '@/lib/earlierAnswer'
import { useActions } from '@/lib/queries'
import { RISK_STYLES, capitalize, humanize } from '@/lib/statusStyles'

/** A summary of the proposed actions. Dry-run and approval stay on the Actions tab. */
export function ActionTile({
  incidentId,
  onOpenActions,
  earlierRuns = null,
  className,
}: {
  incidentId: string
  onOpenActions: () => void
  /** Set after a re-run ended without an answer: an action an earlier run proposed says so. */
  earlierRuns?: EarlierRuns | null
  className?: string
}) {
  const aiTimes = useAiTimes()
  const { data: actions, isLoading, isError, error } = useActions(incidentId)

  // A real link, so it can open in a new tab; a plain click switches tabs in place.
  const openTab = (event: MouseEvent) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return
    event.preventDefault()
    onOpenActions()
  }

  return (
    <Tile title="Proposed action" className={className}>
      {isLoading ? (
        <StateNote>Loading actions…</StateNote>
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'Remediation actions could not be loaded.'}
        </StateNote>
      ) : !actions ? (
        <StateNote>The backend does not offer remediation actions yet.</StateNote>
      ) : actions.length === 0 ? (
        <StateNote>No remediation action has been proposed for this incident yet.</StateNote>
      ) : (
        <ul className="flex flex-col divide-y divide-line">
          {actions.map((action) => {
            const fromRun = runLabelFor(earlierRuns, action.investigation_id)
            return (
            <li key={action.id} className="flex flex-col gap-2.5 py-3 first:pt-0">
              {fromRun ? (
                <p data-earlier-run="" className="text-[13px] font-bold text-ink">
                  {fromRun}
                </p>
              ) : null}
              <p className="text-[22px] leading-[1.2] font-[780] tracking-[-0.02em] wrap-anywhere text-ink font-stretch-[118%]">
                {capitalize(humanize(action.action_id))} on {action.target}
              </p>
              <div className="flex flex-wrap gap-2">
                <ActionStatusBadge action={action} />
                <Badge variant="outline" className={RISK_STYLES[action.risk]}>
                  {capitalize(action.risk)} risk
                </Badge>
              </div>
              {action.expected_effect ? (
                <p className="text-sm wrap-anywhere text-ink">
                  <span className="text-ink-muted">Expected effect: </span>
                  {aiTimes(action.expected_effect)}
                </p>
              ) : null}
            </li>
            )
          })}
        </ul>
      )}

      <Button asChild variant="outline" className="mt-3">
        <a href="?tab=actions" onClick={openTab}>
          Open the Actions tab
        </a>
      </Button>
    </Tile>
  )
}
