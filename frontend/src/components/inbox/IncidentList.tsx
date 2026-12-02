import { useState } from 'react'

import { IncidentRow } from '@/components/inbox/IncidentRow'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useIncidents } from '@/lib/queries'
import type { IncidentStatus } from '@/types/api'

type StatusFilter = 'all' | IncidentStatus

const FILTER_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'All statuses' },
  { value: 'open', label: 'Open' },
  { value: 'investigating', label: 'Investigating' },
  { value: 'awaiting_review', label: 'Awaiting review' },
  { value: 'remediating', label: 'Remediating' },
  { value: 'closed', label: 'Closed' },
]

export function IncidentList({ className }: { className?: string }) {
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const { data: incidents, isLoading, isError, error } = useIncidents(
    statusFilter === 'all' ? undefined : statusFilter,
  )

  return (
    <Card className={className}>
      <CardHeader className="flex flex-row items-center justify-between gap-4">
        <div className="space-y-2">
          <CardTitle className="text-sm font-medium">Incidents</CardTitle>
          <CardDescription>Grouped alert storms awaiting diagnosis or human review.</CardDescription>
        </div>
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
      </CardHeader>

      <CardContent className="flex flex-1 flex-col">
        {isLoading ? (
          <div className="flex flex-col gap-4">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-14 w-full" />
            ))}
          </div>
        ) : isError ? (
          <div className="flex min-h-24 flex-1 items-center justify-center rounded-md border border-critical/40 bg-critical/5 p-4 text-sm text-critical">
            {error instanceof Error ? error.message : 'Failed to load incidents.'}
          </div>
        ) : !incidents || incidents.length === 0 ? (
          <div className="flex min-h-24 flex-1 items-center justify-center rounded-md border border-dashed p-6 text-sm text-muted-foreground">
            No incidents match the selected filter.
          </div>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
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
      </CardContent>
    </Card>
  )
}
