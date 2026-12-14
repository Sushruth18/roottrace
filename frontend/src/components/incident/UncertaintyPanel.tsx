import { AlertTriangleIcon, CircleXIcon } from 'lucide-react'

import { MechanismText } from '@/components/incident/CitationChip'
import { FieldLabel, Section } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { humanize } from '@/lib/statusStyles'
import type {
  CitationVerification,
  CoverageStatus,
  HypothesisView,
  Investigation,
  ServiceCoverage,
} from '@/types/api'
import { SERVICES } from '@/types/domain'

// Only gaps get a box: "Available" is the expected state and stays plain text.
const COVERAGE_GAP_STYLES: Record<Exclude<CoverageStatus, 'available'>, string> = {
  partial: 'border-warning text-warning',
  missing: 'border-critical text-critical',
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
    return <span className="text-sm text-muted-foreground">{COVERAGE_LABELS.available}</span>
  }
  const Icon = COVERAGE_GAP_ICONS[status]
  return (
    <Badge variant="outline" className={COVERAGE_GAP_STYLES[status]}>
      <Icon aria-hidden />
      {COVERAGE_LABELS[status]}
    </Badge>
  )
}

interface UncertaintyPanelProps {
  investigation: Investigation
  activeHypothesis?: HypothesisView
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function UncertaintyPanel({
  investigation,
  activeHypothesis,
  validEvidenceIds,
  onSelectEvidence,
}: UncertaintyPanelProps) {
  const topHypothesis = activeHypothesis ?? investigation.hypotheses[0]
  const alternatives = investigation.hypotheses.filter(
    (h) => !topHypothesis || h.id !== topHypothesis.id,
  )
  const hypothesisMissing = investigation.hypotheses.flatMap((h) =>
    (h.missing_evidence ?? []).map((item) => ({
      rank: h.rank,
      service: h.suspected_service,
      text: item,
    })),
  )

  const breakdown = topHypothesis?.confidence_breakdown

  return (
    <Section title="What we don't know">
      <div className="flex max-w-prose flex-col gap-1">
        <FieldLabel>Key uncertainty</FieldLabel>
        <p className="text-base text-foreground">
          {investigation.uncertainty ?? 'Not reported by backend'}
        </p>
      </div>

      {topHypothesis ? (
        <div className="flex flex-col gap-2">
          <FieldLabel>
            Confidence breakdown for rank {topHypothesis.rank},{' '}
            <span translate="no">{topHypothesis.suspected_service}</span>
          </FieldLabel>
          {breakdown ? (
            <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
              <div>
                <dt className="text-xs text-muted-foreground">Verified share</dt>
                <dd className="text-foreground">{Math.round(breakdown.verified_share * 100)}%</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Agreement</dt>
                <dd className="text-foreground">{Math.round(breakdown.scorer_agreement * 100)}%</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Coverage</dt>
                <dd className="text-foreground">{Math.round(breakdown.coverage * 100)}%</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Contradiction</dt>
                <dd className="text-foreground">
                  {Math.round(breakdown.contradiction_penalty * 100)}%
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Model&apos;s own label</dt>
                <dd className="text-foreground">{breakdown.model_label}</dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">Not reported by backend</p>
          )}
        </div>
      ) : null}

      <div className="flex flex-col gap-2">
        <FieldLabel>Telemetry coverage</FieldLabel>
        <Table>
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
            {SERVICES.map((service) => {
              const row = investigation.coverage[service]
              return (
                <TableRow key={service} className="hover:bg-transparent">
                  <TableCell translate="no" className="text-sm text-foreground">
                    {service}
                  </TableCell>
                  {SIGNAL_KEYS.map((key) => {
                    const status = row?.[key] ?? 'missing'
                    return (
                      <TableCell key={key}>
                        <CoverageCell status={status} />
                      </TableCell>
                    )
                  })}
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <FieldLabel>Data gaps ({investigation.data_gaps.length})</FieldLabel>
          {investigation.data_gaps.length === 0 ? (
            <p className="text-sm text-muted-foreground">No gaps in telemetry reported.</p>
          ) : (
            <ul className="flex flex-col divide-y text-sm text-foreground">
              {investigation.data_gaps.map((gap) => (
                <li key={gap} className="py-2">
                  <MechanismText
                    as="span"
                    text={gap}
                    validEvidenceIds={validEvidenceIds}
                    onSelectEvidence={onSelectEvidence}
                  />
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-col gap-2">
          <FieldLabel>Missing evidence ({hypothesisMissing.length})</FieldLabel>
          {hypothesisMissing.length === 0 ? (
            <p className="text-sm text-muted-foreground">No missing evidence listed.</p>
          ) : (
            <ul className="flex flex-col divide-y text-sm text-foreground">
              {hypothesisMissing.map((item) => (
                <li key={`${item.rank}-${item.text}`} className="py-2">
                  <span className="mr-2 text-xs text-muted-foreground">
                    Rank {item.rank}, <span translate="no">{item.service}</span>
                  </span>
                  {item.text}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {alternatives.length > 0 ? (
        <div className="flex flex-col gap-2">
          <FieldLabel>Alternative hypotheses ({alternatives.length})</FieldLabel>
          <ul className="flex flex-col divide-y text-sm">
            {alternatives.map((alt) => (
              <li key={alt.id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 py-2">
                <span className="w-14 text-muted-foreground">Rank {alt.rank}</span>
                <span className="text-foreground">{alt.suspected_service}</span>
                <span className="text-muted-foreground">{humanize(alt.fault_category)}</span>
                <span className="ml-auto text-muted-foreground">{alt.confidence} confidence</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Section>
  )
}
