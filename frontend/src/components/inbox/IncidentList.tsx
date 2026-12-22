import { useState } from 'react'

import { IncidentRow } from '@/components/inbox/IncidentRow'
import { RefreshFailed, Section, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Table, TableBody, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { sortIncidents } from '@/lib/inboxView'
import { useIncidents } from '@/lib/queries'
import { isActiveIncident } from '@/lib/statusStyles'
import type { IncidentStatus } from '@/types/api'

type StatusFilter = 'all' | IncidentStatus

const FILTER_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'All statuses' },
  { value: 'open', label: 'Open' },
  { value: 'investigating', label: 'Investigating' },
  { value: 'diagnosed', label: 'Diagnosed' },
  { value: 'mitigating', label: 'Mitigating' },
  { value: 'resolved', label: 'Resolved' },
]

export function IncidentList({ className }: { className?: string }) {
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const { data, isPending, isError, error, refetch } = useIncidents(
    statusFilter === 'all' ? undefined : statusFilter,
  )
  const incidents = data ? sortIncidents(data) : undefined
  const openCount = incidents?.filter((incident) => isActiveIncident(incident.status)).length ?? 0

  return (
    <Section
      title="Incidents"
      description={
        incidents && incidents.length > 0
          ? `${openCount} open, ${incidents.length - openCount} resolved.`
          : undefined
      }
      className={className}
      actions={
        <Select
          value={statusFilter}
          onValueChange={(value) => setStatusFilter(value as StatusFilter)}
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
      }
    >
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
      ) : !incidents || incidents.length === 0 ? (
        <StateNote>No incidents match this filter.</StateNote>
      ) : (
        <Table scrollLabel="Incidents">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Incident</TableHead>
              <TableHead>Severity</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Alerts</TableHead>
              <TableHead>Opened</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {incidents.map((incident) => (
              <IncidentRow key={incident.id} incident={incident} />
            ))}
          </TableBody>
        </Table>
      )}
    </Section>
  )
}
