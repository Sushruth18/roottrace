import { useContext, useState } from 'react'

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
import { formatSummaryPreview, formatUtcWindow } from '@/lib/evidenceFormat'
import { DRAWER_ID, OpenEvidenceContext, type SelectEvidence } from '@/lib/openEvidence'
import { useEvidenceList } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { CitationVerification, EvidenceType, Service } from '@/types/api'
import { EVIDENCE_TYPES, SERVICES } from '@/types/domain'

const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy text-ink',
  contradicted: 'border-critical text-critical-text',
  unverified: 'border-line-strong text-ink-muted',
  hallucinated: 'border-critical text-critical-text',
}

const VERIFICATION_LABELS: Record<CitationVerification, string> = {
  verified: 'Verified',
  contradicted: 'Contradicted',
  unverified: 'Unverified',
  hallucinated: 'Hallucinated',
}

interface SignalsTabProps {
  investigationId: string
  selectedService: Service | null
  onSelectEvidence: SelectEvidence
}

export function SignalsTab({
  investigationId,
  selectedService,
  onSelectEvidence,
}: SignalsTabProps) {
  const openId = useContext(OpenEvidenceContext)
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
      title={<span data-evidence-heading>Signals</span>}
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
                <SelectItem key={svc} value={svc} translate="no">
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
                  aria-expanded={item.id === openId}
                  aria-controls={item.id === openId ? DRAWER_ID : undefined}
                  onClick={(e) =>
                    onSelectEvidence(item.id, item.verification ?? undefined, e.currentTarget)
                  }
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      onSelectEvidence(item.id, item.verification ?? undefined, e.currentTarget)
                    }
                  }}
                  className={cn(
                    'cursor-pointer focus-visible:bg-tile-2',
                    item.id === openId && 'bg-link-tint hover:bg-link-tint',
                  )}
                >
                  <TableCell className="font-mono text-[13px] text-link">{item.id}</TableCell>
                  <TableCell className="text-sm text-foreground">{humanize(item.type)}</TableCell>
                  <TableCell translate="no" className="text-sm text-muted-foreground">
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
