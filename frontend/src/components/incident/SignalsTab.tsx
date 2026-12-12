import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Section, StateNote } from '@/components/layout/Section'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useEvidenceList } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import type { CitationVerification, EvidenceType, Service } from '@/types/api'
import { EVIDENCE_TYPES, SERVICES } from '@/types/domain'

const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy text-healthy',
  contradicted: 'border-critical text-critical',
  unverified: 'border-rule text-muted-foreground',
  hallucinated: 'border-critical text-critical',
}

const VERIFICATION_LABELS: Record<CitationVerification, string> = {
  verified: 'Verified',
  contradicted: 'Contradicted',
  unverified: 'Unverified',
  hallucinated: 'Hallucinated',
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
  return entries.join('; ') || '—'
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
      <Section
        title="Signals"
        description="Run an investigation to collect telemetry signals for this incident."
      />
    )
  }

  return (
    <Section
      title="Signals"
      actions={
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
                  {humanize(t)}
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
      }
    >
        {isLoading ? (
          <StateNote>Loading signals…</StateNote>
        ) : isError ? (
          <StateNote tone="critical">
            {error instanceof Error ? error.message : 'Signals could not be loaded.'}
          </StateNote>
        ) : !items || items.length === 0 ? (
          <StateNote>No signals match these filters.</StateNote>
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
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
                  className="cursor-pointer focus-visible:bg-panel focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
                >
                  <TableCell className="font-mono text-xs text-primary">{item.id}</TableCell>
                  <TableCell className="text-sm text-foreground">{humanize(item.type)}</TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {item.service ?? '—'}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {formatUtcWindow(item.ts_start, item.ts_end)}
                  </TableCell>
                  <TableCell>
                    {item.verification ? (
                      <Badge variant="outline" className={VERIFICATION_STYLES[item.verification]}>
                        {VERIFICATION_LABELS[item.verification]}
                      </Badge>
                    ) : (
                      <span className="text-xs text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className="max-w-md truncate text-sm text-foreground">
                    {formatSummaryPreview(item.summary)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
    </Section>
  )
}
