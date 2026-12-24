import { useEffect, useRef, useState } from 'react'

import { AlertRow } from '@/components/inbox/AlertRow'
import { RefreshFailed, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { useAlerts, useIncidents } from '@/lib/queries'
import { useNow } from '@/lib/useNow'
import type { IncidentStatus } from '@/types/api'

/** The feed shows this many alerts, newest first, and this many more each time Show more is pressed. */
export const FEED_PAGE_SIZE = 10

/** How often the age of an alert is looked at again: "not grouped yet" turns into "not part of an incident". */
const CLOCK_MS = 30_000

/** Every alert the Inbox has, ten at a time. Its heading is LatestAlerts'. */
export function AlertFeed() {
  const { data: alerts, isPending, isError, error, refetch } = useAlerts()
  // Same query as the unfiltered incident list, so usually already cached.
  const { data: incidents } = useIncidents()
  const statusById = new Map<string, IncidentStatus>(
    (incidents ?? []).map((incident) => [incident.id, incident.status]),
  )

  const now = useNow(true, CLOCK_MS)
  const list = useRef<HTMLUListElement>(null)
  // Show more removes its own button when nothing is left; focus goes to the first row it added instead.
  const focusRow = useRef<number | null>(null)

  const total = alerts?.length ?? 0
  // The feed refreshes every few seconds and new alerts land on top. It shows down to the oldest alert it
  // showed before, so no row the reader could see (or had focused) drops off the end. The list is capped by
  // the server, so a count would not do: the oldest row shown is kept by its id.
  const [lastShownId, setLastShownId] = useState<string | null>(null)
  const anchor = alerts && lastShownId !== null ? alerts.findIndex((alert) => alert.id === lastShownId) : -1
  const shown = anchor >= 0 ? anchor + 1 : Math.min(FEED_PAGE_SIZE, total)
  const lastId = alerts && shown > 0 ? alerts[shown - 1].id : null
  // First data, or the oldest row shown has left the list: keep the rows shown now from here on.
  if (anchor < 0 && lastId !== null && lastId !== lastShownId) setLastShownId(lastId)

  useEffect(() => {
    if (focusRow.current === null) return
    ;(list.current?.children[focusRow.current] as HTMLElement | undefined)?.focus()
    focusRow.current = null
  }, [shown])

  const visible = alerts?.slice(0, shown) ?? []

  const showMore = () => {
    if (!alerts) return
    const next = Math.min(shown + FEED_PAGE_SIZE, total)
    if (next >= total) focusRow.current = shown
    setLastShownId(alerts[next - 1].id)
  }

  return (
    <div className="flex flex-col gap-4">
      {isError && alerts ? <RefreshFailed what="alerts" error={error} onRetry={() => void refetch()} /> : null}
      {isPending ? (
        <StateNote>Loading alerts…</StateNote>
      ) : isError && !alerts ? (
        <div className="flex flex-col items-start gap-2">
          <StateNote tone="critical" className="pb-0">
            {error instanceof Error ? error.message : 'Alerts could not be loaded.'}
          </StateNote>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            Try again
          </Button>
        </div>
      ) : total === 0 ? (
        <StateNote>No alerts received yet.</StateNote>
      ) : (
        <>
          <ul ref={list} className="flex flex-col divide-y divide-rule border-t-3 border-current">
            {visible.map((alert) => (
              <AlertRow
                key={alert.id}
                alert={alert}
                now={now}
                incidentStatus={alert.incident_id ? statusById.get(alert.incident_id) : undefined}
              />
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3">
            {visible.length < total ? (
              <Button type="button" variant="outline" onClick={showMore}>
                Show more
              </Button>
            ) : null}
            <p aria-live="polite" className="text-sm text-muted-foreground">
              {visible.length < total ? `Showing ${visible.length} of ${total} alerts, newest first.` : `Showing all ${total} alerts.`}
            </p>
          </div>
        </>
      )}
    </div>
  )
}
