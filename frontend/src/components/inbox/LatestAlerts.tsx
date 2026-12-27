import { useId, useState } from 'react'
import { Link } from 'react-router'

import { AlertFeed } from '@/components/inbox/AlertFeed'
import { StatsStrip } from '@/components/inbox/StatsStrip'
import { RefreshFailed } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import { PLACEMENT_LABELS, alertPlacement } from '@/lib/alertGrouping'
import { useAlerts, useStats } from '@/lib/queries'
import { SEVERITY_LABELS } from '@/lib/statusStyles'
import { ALERT_LIST_LIMIT } from '@/lib/street'
import { formatIstMinute } from '@/lib/time'
import { useNow } from '@/lib/useNow'
import type { Alert } from '@/types/api'

const LATEST = 3

function LatestAlert({ alert, now }: { alert: Alert; now: number }) {
  const placement = alertPlacement(alert, now)
  return (
    <li className="min-w-0 border-t-3 border-current pt-3 pb-3.5 text-base wrap-anywhere">
      <p className="text-[18px] font-bold">
        {alert.name} on <span translate="no">{alert.service ?? 'unknown service'}</span>
      </p>
      {alert.summary ? <p>{alert.summary}</p> : null}
      <p>
        {SEVERITY_LABELS[alert.severity]}. {formatIstMinute(alert.started_at)} IST,{' '}
        {placement.kind === 'incident' ? (
          <Link
            to={`/incidents/${placement.incidentId}`}
            translate="no"
            className="font-bold whitespace-nowrap text-link underline underline-offset-4"
          >
            {placement.incidentId}
          </Link>
        ) : (
          PLACEMENT_LABELS[placement.kind].toLowerCase()
        )}
      </p>
    </li>
  )
}

/** The newest three alerts, and the whole feed on request. */
export function LatestAlerts() {
  const { data: stats, isLoading, isError } = useStats()
  const { data: alerts, isError: alertsFailed, error, refetch } = useAlerts()
  const [open, setOpen] = useState(false)
  const now = useNow(true, 30_000)
  const listId = useId()

  const total = alerts?.length ?? 0
  // Loading, empty and error states are the feed's own.
  const showFeed = open || total === 0

  return (
    <Band as="section" tone="fog" aria-labelledby={`${listId}-title`} className="flex-1">
      <StreetColumn className="pt-11 pb-13">
        <div className="mb-4.5 flex flex-wrap items-center justify-between gap-x-8 gap-y-3.5">
          <div className="flex min-w-0 flex-col gap-2.5">
            <h2 id={`${listId}-title`} className="type-street-heading">
              Latest alerts
            </h2>
            <StatsStrip stats={stats} isLoading={isLoading} isError={isError} />
          </div>
          {total > LATEST ? (
            <Button
              type="button"
              variant="line"
              size="street"
              aria-expanded={open}
              aria-controls={listId}
              onClick={() => setOpen(!open)}
            >
              {/* A full list may not be all of them, so then it says how many it has. */}
              {open ? `Show the latest ${LATEST}` : total >= ALERT_LIST_LIMIT ? `Show the latest ${total}` : `Show all ${total}`}
            </Button>
          ) : null}
        </div>
        <div id={listId}>
          {showFeed ? (
            <AlertFeed />
          ) : (
            <>
              {alertsFailed ? (
                <div className="pb-4">
                  <RefreshFailed what="alerts" error={error} onRetry={() => void refetch()} />
                </div>
              ) : null}
              <ul className="grid gap-x-9 min-[901px]:grid-cols-3">
                {alerts?.slice(0, LATEST).map((alert) => (
                  <LatestAlert key={alert.id} alert={alert} now={now} />
                ))}
              </ul>
            </>
          )}
        </div>
      </StreetColumn>
    </Band>
  )
}
