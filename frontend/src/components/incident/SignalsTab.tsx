import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useEvidenceList } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type { CitationVerification, EvidenceType, Service } from '@/types/api'
import { EVIDENCE_TYPES, SERVICES } from '@/types/domain'

const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy/50 bg-healthy/10 text-healthy',
  contradicted: 'border-critical/50 bg-critical/10 text-critical',
  unverified: 'border-border bg-muted text-muted-foreground',
  hallucinated: 'border-critical/50 bg-critical/10 text-critical',
}

function formatUtcWindow(start: string | null, end: string | null): string {
  const fmt = (iso: string | null) => {
    if (!iso) return null
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    return d.toISOString().replace('T', ' ').slice(11, 19) + 'Z'
  }
  const s = fmt(start)
  const e = fmt(end)
  if (!s && !e) return '—'
  if (s && e && s !== e) return `${s} – ${e}`
  return s ?? e ?? '—'
}

function formatSummaryPreview(summary: Record<string, unknown>): string {
  if (typeof summary.text === 'string' && summary.text.trim()) {
    return summary.text
  }
  const entries = Object.entries(summary)
    .slice(0, 3)
    .map(([key, value]) => {
      const rendered =
        typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
          ? String(value)
          : JSON.stringify(value)
      return `${key}: ${rendered}`
    })
  return entries.join(' · ') || '—'
}

interface SignalsTabProps {
  investigationId: string
  selectedService: Service | null
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function SignalsTab({
  investigationId,
  selectedService,
  onSelectEvidence,
}: SignalsTabProps) {
  const [typeFilter, setTypeFilter] = useState<'all' | EvidenceType>('all')
  const [serviceOverride, setServiceOverride] = useState<'all' | Service>('all')

  const effectiveService = selectedService ?? (serviceOverride === 'all' ? undefined : serviceOverride)

  const { data: items, isLoading, isError, error } = useEvidenceList(investigationId, {
    type: typeFilter === 'all' ? undefined : typeFilter,
    service: effectiveService,
  })

  if (!investigationId) {
    return (
      <Card>
        <CardContent className="p-6 text-sm text-muted-foreground">
          Run an investigation to inspect collected telemetry signals.
        </CardContent>
      </Card>
    )
  }

  return (
    <Card className="gap-4">
      <CardHeader className="flex flex-wrap items-center justify-between gap-4 sm:flex-row">
        <div className="space-y-2">
          <CardTitle className="text-sm font-medium">Signals</CardTitle>
          <CardDescription>
            Collected evidence items across metrics, log clusters, traces, k8s events, and changes.
          </CardDescription>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select
            value={typeFilter}
            onValueChange={(value) => setTypeFilter(value as 'all' | EvidenceType)}
          >
            <SelectTrigger aria-label="Filter signals by type" className="w-40">
              <SelectValue placeholder="All types" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All types</SelectItem>
              {EVIDENCE_TYPES.map((t) => (
                <SelectItem key={t} value={t}>
                  {t}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select
            value={selectedService ?? serviceOverride}
            disabled={selectedService !== null}
            onValueChange={(value) => setServiceOverride(value as 'all' | Service)}
          >
            <SelectTrigger aria-label="Filter signals by service" className="w-36">
              <SelectValue placeholder="All services" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All services</SelectItem>
              {SERVICES.map((svc) => (
                <SelectItem key={svc} value={svc}>
                  {svc}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </CardHeader>

      <CardContent>
        {isLoading ? (
          <div className="flex flex-col gap-4">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-48 w-full" />
          </div>
        ) : isError ? (
          <div className="rounded-lg border border-critical/40 bg-critical/5 p-4 text-sm text-critical">
            {error instanceof Error ? error.message : 'Failed to load evidence signals.'}
          </div>
        ) : !items || items.length === 0 ? (
          <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
            No evidence signals match the selected filters.
          </div>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>ID</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Service</TableHead>
                <TableHead>Window</TableHead>
                <TableHead>Verification</TableHead>
                <TableHead>Summary</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((item) => (
                <TableRow
                  key={item.id}
                  tabIndex={0}
                  role="button"
                  onClick={() => onSelectEvidence(item.id, item.verification ?? undefined)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      onSelectEvidence(item.id, item.verification ?? undefined)
                    }
                  }}
                  className="cursor-pointer focus-visible:bg-surface-raised focus-visible:outline-none"
                >
                  <TableCell className="font-mono text-xs text-primary">{item.id}</TableCell>
                  <TableCell>
                    <Badge variant="outline" className="font-mono text-xs text-foreground">
                      {item.type}
                    </Badge>
                  </TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">
                    {item.service ?? '—'}
                  </TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">
                    {formatUtcWindow(item.ts_start, item.ts_end)}
                  </TableCell>
                  <TableCell>
                    {item.verification ? (
                      <Badge
                        variant="outline"
                        className={cn('capitalize', VERIFICATION_STYLES[item.verification])}
                      >
                        {item.verification}
                      </Badge>
                    ) : (
                      <span className="text-xs text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className="max-w-md truncate text-xs text-foreground">
                    {formatSummaryPreview(item.summary)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}
