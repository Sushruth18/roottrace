import { useId, type MouseEvent } from 'react'

import { ActionStatusBadge } from '@/components/actions/ActionStatusBadge'
import { LoadFailed, StateNote } from '@/components/layout/Section'
import { Band } from '@/components/street/Band'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { notAllowedReason } from '@/lib/actionReason'
import { actionPhase } from '@/lib/actionState'
import { fixPhrase } from '@/lib/actionStory'
import { useAiTimes } from '@/lib/aiTextTimes'
import { runLabelFor, type EarlierRuns } from '@/lib/earlierAnswer'
import { useActions } from '@/lib/queries'
import { RISK_STYLES, capitalize, humanize } from '@/lib/statusStyles'
import type { ActionRecord } from '@/types/api'

/** No person has approved it yet, and one still can. */
const awaitsApproval = (action: ActionRecord) => ['proposed', 'dry_run_done'].includes(actionPhase(action))

/** The suggested fix, in short. Dry-run and approval stay on the Actions tab. */
export function ActionTile({
  incidentId,
  onOpenActions,
  earlierRuns = null,
}: {
  incidentId: string
  onOpenActions: () => void
  /** Set after a re-run ended without an answer: an action an earlier run proposed says so. */
  earlierRuns?: EarlierRuns | null
}) {
  const headingId = useId()
  const aiTimes = useAiTimes()
  const { data: actions, isLoading, isError, error, refetch } = useActions(incidentId)
  // One known action is named in the heading; anything else has a heading of its own.
  const only = actions?.length === 1 ? fixPhrase(actions[0]) : null

  // A real link, so it can open in a new tab; a plain click switches tabs in place.
  const openTab = (event: MouseEvent) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return
    event.preventDefault()
    onOpenActions()
  }

  return (
    <Band as="section" tone="sun" aria-labelledby={headingId} className="street-half flex flex-col items-start gap-3.5">
      <h2 id={headingId} className="type-street-heading wrap-anywhere">
        {only ? `Suggested fix: ${only}` : actions && actions.length > 1 ? 'Suggested fixes' : 'Suggested fix'}
      </h2>
      {isLoading ? (
        <StateNote className="py-0 text-[18px] text-inherit">Loading actions…</StateNote>
      ) : isError ? (
        <LoadFailed
          error={error}
          fallback="Remediation actions could not be loaded."
          onRetry={() => void refetch()}
          className="text-[18px]"
        />
      ) : !actions ? (
        <StateNote className="py-0 text-[18px] text-inherit">
          The backend does not offer remediation actions yet.
        </StateNote>
      ) : actions.length === 0 ? (
        <StateNote className="py-0 text-[18px] text-inherit">
          No remediation action has been proposed for this incident yet.
        </StateNote>
      ) : (
        <ul className="flex w-full flex-col divide-y divide-current/40">
          {actions.map((action) => {
            const fromRun = runLabelFor(earlierRuns, action.investigation_id)
            const whyNot = notAllowedReason(action)
            return (
              <li key={action.id} className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0">
                {fromRun ? (
                  <p data-earlier-run="" className="text-base font-bold">
                    {fromRun}
                  </p>
                ) : null}
                {only ? null : (
                  <h3 className="type-street-part wrap-anywhere">
                    {capitalize(fixPhrase(action) ?? `${humanize(action.action_id)} on ${action.target}`)}
                  </h3>
                )}
                <div className="flex flex-wrap gap-2">
                  <ActionStatusBadge action={action} />
                  <Badge variant="outline" className={RISK_STYLES[action.risk]}>
                    {capitalize(action.risk)} risk
                  </Badge>
                </div>
                {action.expected_effect ? (
                  <p className="max-w-[28em] text-[18px] wrap-anywhere">
                    <span>Expected effect: </span>
                    {aiTimes(action.expected_effect)}
                  </p>
                ) : null}
                {whyNot ? (
                  <p className="max-w-[28em] text-[18px] font-bold wrap-anywhere">{whyNot}</p>
                ) : awaitsApproval(action) ? (
                  <p className="text-[18px] font-bold">Nothing changes until a person approves it.</p>
                ) : null}
              </li>
            )
          })}
        </ul>
      )}

      <Button asChild variant="solid" size="street" className="mt-1">
        <a href="?tab=actions" onClick={openTab}>
          Open the Actions tab
        </a>
      </Button>
    </Band>
  )
}
