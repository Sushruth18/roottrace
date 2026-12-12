import { useState } from 'react'

import { IncidentRow } from '@/components/inbox/IncidentRow'
import { Section, StateNote } from '@/components/layout/Section'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Table, TableBody, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useIncidents } from '@/lib/queries'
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
  const { data: incidents, isLoading, isError, error } = useIncidents(
    statusFilter === 'all' ? undefined : statusFilter,
  )

  return (
    <Section
      title="Incidents"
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
      {isLoading ? (
        <StateNote>Loading incidents…</StateNote>
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'Incidents could not be loaded.'}
        </StateNote>
      ) : !incidents || incidents.length === 0 ? (
        <StateNote>No incidents match this filter.</StateNote>
      ) : (
        <Table>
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
