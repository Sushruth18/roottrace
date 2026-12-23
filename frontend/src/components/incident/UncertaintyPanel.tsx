import { AlertTriangleIcon, ChevronRightIcon, CircleXIcon } from 'lucide-react'

import { MechanismText, UnlistedChipNote } from '@/components/incident/CitationChip'
import { FieldLabel } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useAiTimes } from '@/lib/aiTextTimes'
import { hasUnlistedChip } from '@/lib/unlistedChip'
import type {
  CitationVerification,
  CoverageStatus,
  Investigation,
  ServiceCoverage,
} from '@/types/api'
import { SERVICES } from '@/types/domain'

// Only gaps get a box: "Available" is the expected state and stays plain text.
const COVERAGE_GAP_STYLES: Record<Exclude<CoverageStatus, 'available'>, string> = {
  partial: 'border-warning text-warning-text',
  missing: 'border-critical text-critical-text',
}

const COVERAGE_GAP_ICONS = {
  partial: AlertTriangleIcon,
  missing: CircleXIcon,
} as const

const COVERAGE_LABELS: Record<CoverageStatus, string> = {
  available: 'Available',
  partial: 'Partial',
  missing: 'Missing',
}

const SIGNAL_KEYS: (keyof ServiceCoverage)[] = ['metrics', 'logs', 'traces', 'events']

function CoverageCell({ status }: { status: CoverageStatus }) {
  if (status === 'available') {
    return <span className="text-ink-muted">{COVERAGE_LABELS.available}</span>
  }
  const Icon = COVERAGE_GAP_ICONS[status]
  return (
    <Badge variant="outline" className={COVERAGE_GAP_STYLES[status]}>
      <Icon aria-hidden />
      {COVERAGE_LABELS[status]}
    </Badge>
  )
}

function Coverage({ coverage }: { coverage: Investigation['coverage'] }) {
  const gaps = SERVICES.flatMap((service) =>
    SIGNAL_KEYS.filter((key) => (coverage[service]?.[key] ?? 'missing') !== 'available'),
  ).length

  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-[13px] font-bold text-ink-muted [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="size-4 shrink-0 group-open:rotate-90" aria-hidden />
        {gaps === 0 ? 'Coverage: all signals available' : `Coverage: ${gaps} ${gaps === 1 ? 'gap' : 'gaps'}`}
      </summary>
      <div className="pt-2">
        <Table scrollLabel="Telemetry coverage">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Service</TableHead>
              <TableHead>Metrics</TableHead>
              <TableHead>Logs</TableHead>
              <TableHead>Traces</TableHead>
              <TableHead>Events</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {SERVICES.map((service) => (
              <TableRow key={service} className="hover:bg-transparent">
                <TableCell translate="no" className="text-ink">
                  {service}
                </TableCell>
                {SIGNAL_KEYS.map((key) => (
                  <TableCell key={key}>
                    <CoverageCell status={coverage[service]?.[key] ?? 'missing'} />
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </details>
  )
}

interface UncertaintyPanelProps {
  investigation: Investigation
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

/** "What we don't know", a section of the answer tile. Always visible, never a tooltip. */
export function UncertaintyPanel({
  investigation,
  validEvidenceIds,
  onSelectEvidence,
}: UncertaintyPanelProps) {
  const aiTimes = useAiTimes()
  const missing = investigation.hypotheses.flatMap((h) =>
    (h.missing_evidence ?? []).map((item) => ({
      rank: h.rank,
      service: h.suspected_service,
      text: item,
    })),
  )

  return (
    <section className="flex flex-col gap-4 border-t border-line pt-4">
      <h3 className="flex items-center gap-1.5 text-[13px] font-bold text-warning-text">
        <AlertTriangleIcon className="size-3.5 shrink-0 text-warning" aria-hidden />
        What we don't know
      </h3>

      <div className="flex flex-col gap-1">
        <FieldLabel>Key uncertainty</FieldLabel>
        <p className="max-w-[72ch] text-[15px] wrap-anywhere text-ink">
          {investigation.uncertainty ?? 'Not reported by backend'}
        </p>
      </div>

      <div className="flex flex-col gap-1">
        <FieldLabel>Data gaps ({investigation.data_gaps.length})</FieldLabel>
        {investigation.data_gaps.length === 0 ? (
          <p className="text-sm text-ink-muted">No gaps in telemetry reported.</p>
        ) : (
          <ul className="list-disc pl-5 text-[15px] text-ink">
            {investigation.data_gaps.map((gap) => (
              <li key={gap}>
                <MechanismText
                  as="span"
                  text={gap}
                  validEvidenceIds={validEvidenceIds}
                  onSelectEvidence={onSelectEvidence}
                  className="text-[15px]"
                />
              </li>
            ))}
          </ul>
        )}
        {investigation.data_gaps.some((gap) => hasUnlistedChip(gap, validEvidenceIds)) ? (
          <UnlistedChipNote />
        ) : null}
      </div>

      <div className="flex flex-col gap-1">
        <FieldLabel>Missing evidence ({missing.length})</FieldLabel>
        {missing.length === 0 ? (
          <p className="text-sm text-ink-muted">No missing evidence listed.</p>
        ) : (
          <ul className="list-disc pl-5 text-[15px] text-ink">
            {missing.map((item) => (
              <li key={`${item.rank}-${item.text}`} className="wrap-anywhere">
                <span className="mr-2 text-[13px] text-ink-muted">
                  Rank {item.rank}, <span translate="no">{item.service}</span>
                </span>
                {aiTimes(item.text)}
              </li>
            ))}
          </ul>
        )}
      </div>

      <Coverage coverage={investigation.coverage} />
    </section>
  )
}
