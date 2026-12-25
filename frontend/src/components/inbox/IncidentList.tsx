import { useId, useState } from 'react'

import { IncidentRow } from '@/components/inbox/IncidentRow'
import { RefreshFailed, StateNote } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { StreetTable, StreetTableBody, StreetTableHead, StreetTableHeader, StreetTableRow } from '@/components/street/StreetTable'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { sortIncidents } from '@/lib/inboxView'
import { useIncidents } from '@/lib/queries'
import { isActiveIncident } from '@/lib/statusStyles'
import type { IncidentStatus } from '@/types/api'

type StatusFilter = 'all' | IncidentStatus

const FILTER_OPTIONS: { value: StatusFilter; label: string; title: string }[] = [
  { value: 'resolved', label: 'Resolved', title: 'Closed earlier' },
  { value: 'all', label: 'All statuses', title: 'All incidents' },
  { value: 'open', label: 'Open', title: 'Open incidents' },
  { value: 'investigating', label: 'Investigating', title: 'Incidents under investigation' },
  { value: 'diagnosed', label: 'Diagnosed', title: 'Diagnosed incidents' },
  { value: 'mitigating', label: 'Mitigating', title: 'Incidents being mitigated' },
]

/** The table shows this many incidents, newest first, until all are asked for. */
export const LIST_SIZE = 10

/**
 * The incidents as a table: the resolved ones, unless another status is picked. The street above shows what is
 * open whatever is picked here, so the two never disagree.
 */
export function IncidentList() {
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('resolved')
  const [showAll, setShowAll] = useState(false)
  const id = useId()
  // The resolved ones come from the list the street reads too, so opening the page asks for it once.
  const fromServer = statusFilter === 'all' || statusFilter === 'resolved' ? undefined : statusFilter
  const { data, isPending, isError, error, refetch } = useIncidents(fromServer)
  const matching = data?.filter((incident) => statusFilter === 'all' || incident.status === statusFilter)
  const incidents = matching ? sortIncidents(matching) : undefined
  const total = incidents?.length ?? 0
  const openCount = incidents?.filter((incident) => isActiveIncident(incident.status)).length ?? 0
  const { title } = FILTER_OPTIONS.find((option) => option.value === statusFilter)!

  const counts = [openCount > 0 ? `${openCount} open` : null, total > openCount ? `${total - openCount} resolved` : null]
  return (
    <Band as="section" tone="paper" aria-labelledby={`${id}-title`}>
      <StreetColumn className="pt-13 pb-15">
        <div className="mb-5.5 flex flex-wrap items-center justify-between gap-x-8 gap-y-4">
          <h2 id={`${id}-title`} className="type-street-heading">
            {title}
          </h2>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
            {total > 0 ? (
              <p className="text-base">
                {counts.filter(Boolean).join(', ')}. Each small block is one part of the shop.
              </p>
            ) : null}
            <Select
              value={statusFilter}
              onValueChange={(value) => {
                setStatusFilter(value as StatusFilter)
                setShowAll(false)
              }}
            >
              <SelectTrigger aria-label="Filter incidents by status" className="w-44">
                <SelectValue placeholder="All statuses" />
              </SelectTrigger>
              <SelectContent>
                {FILTER_OPTIONS.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="flex flex-col gap-5">
          {isError && incidents ? (
            <RefreshFailed what="incidents" error={error} onRetry={() => void refetch()} />
          ) : null}
          {isPending ? (
            <StateNote>Loading incidents…</StateNote>
          ) : isError && !incidents ? (
            <div className="flex flex-col items-start gap-2">
              <StateNote tone="critical" className="pb-0">
                {error instanceof Error ? error.message : 'Incidents could not be loaded.'}
              </StateNote>
              <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
                Try again
              </Button>
            </div>
          ) : !incidents || total === 0 ? (
            <StateNote>
              {statusFilter === 'resolved' ? 'No resolved incidents yet.' : 'No incidents match this filter.'}
            </StateNote>
          ) : (
            <>
              <StreetTable id={id} aria-label={title}>
                <StreetTableHeader>
                  <StreetTableRow className="hover:bg-transparent">
                    <StreetTableHead>Incident</StreetTableHead>
                    <StreetTableHead>What happened</StreetTableHead>
                    <StreetTableHead>What shook</StreetTableHead>
                    <StreetTableHead>Alerts</StreetTableHead>
                    <StreetTableHead>Opened (IST)</StreetTableHead>
                  </StreetTableRow>
                </StreetTableHeader>
                <StreetTableBody>
                  {(showAll ? incidents : incidents.slice(0, LIST_SIZE)).map((incident) => (
                    <IncidentRow key={incident.id} incident={incident} showStatus={statusFilter === 'all'} />
                  ))}
                </StreetTableBody>
              </StreetTable>
              {total > LIST_SIZE ? (
                <Button
                  type="button"
                  variant="line"
                  size="street"
                  aria-expanded={showAll}
                  aria-controls={id}
                  onClick={() => setShowAll(!showAll)}
                  className="self-start"
                >
                  {showAll ? `Show the newest ${LIST_SIZE}` : `Show all ${total}`}
                </Button>
              ) : null}
            </>
          )}
        </div>
      </StreetColumn>
    </Band>
  )
}
