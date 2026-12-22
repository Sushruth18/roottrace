import { useEffect, useRef, useState } from 'react'

import { AlertRow } from '@/components/inbox/AlertRow'
import { RefreshFailed, Section, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { useAlerts, useIncidents } from '@/lib/queries'
import { useNow } from '@/lib/useNow'
import type { IncidentStatus } from '@/types/api'

/** The feed shows this many alerts, newest first, and this many more each time Show more is pressed. */
export const FEED_PAGE_SIZE = 10

/** How often the age of an alert is looked at again: "not grouped yet" turns into "not part of an incident". */
const CLOCK_MS = 30_000

export function AlertFeed({ className }: { className?: string }) {
  const { data: alerts, isPending, isError, error, refetch } = useAlerts()
  // Same query as the unfiltered incident list, so usually already cached.
  const { data: incidents } = useIncidents()
  const statusById = new Map<string, IncidentStatus>(
    (incidents ?? []).map((incident) => [incident.id, incident.status]),
  )

  const now = useNow(true, CLOCK_MS)
  const [shown, setShown] = useState(FEED_PAGE_SIZE)
  const list = useRef<HTMLUListElement>(null)
  // Show more removes its own button when nothing is left; focus goes to the first row it added instead.
  const focusRow = useRef<number | null>(null)

  useEffect(() => {
    if (focusRow.current === null) return
    ;(list.current?.children[focusRow.current] as HTMLElement | undefined)?.focus()
    focusRow.current = null
  }, [shown])

  const total = alerts?.length ?? 0
  const visible = alerts?.slice(0, shown) ?? []

  const showMore = () => {
    const next = Math.min(shown + FEED_PAGE_SIZE, total)
    if (next >= total) focusRow.current = shown
    setShown(next)
  }

  return (
    <Section title="Alert feed" className={className}>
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
          <ul ref={list} className="flex flex-col divide-y">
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
    </Section>
  )
}
