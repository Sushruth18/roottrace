import { ChevronRightIcon } from 'lucide-react'

import { CitationChip, MechanismText } from '@/components/incident/CitationChip'
import { FieldLabel } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import {
  HYPOTHESIS_STATUS_LABELS,
  HYPOTHESIS_STATUS_LINES,
  HYPOTHESIS_STATUS_TEXT,
  capitalize,
  formatUtcTimestamp,
  humanize,
} from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type {
  CitationVerification,
  VerifiedCitation,
  HypothesisStatus,
  HypothesisView,
} from '@/types/api'

interface HypothesisCardProps {
  hypothesis: HypothesisView
  model: string | null
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

/** Status tag: the line style carries the AI status, the text names it. */
export function HypothesisStatusTag({ status }: { status: HypothesisStatus }) {
  return (
    <Badge
      variant="outline"
      className={cn(HYPOTHESIS_STATUS_LINES[status], HYPOTHESIS_STATUS_TEXT[status])}
    >
      {HYPOTHESIS_STATUS_LABELS[status]}
    </Badge>
  )
}

export function WrittenBy({ model }: { model: string | null }) {
  return (
    <span className="text-xs text-muted-foreground">
      {model ? `Written by ${model}` : 'Model not reported'}
    </span>
  )
}

function useCitations(hypothesis: HypothesisView, validEvidenceIds: ReadonlySet<string>) {
  const supporting = hypothesis.supporting_evidence.filter(
    (c) => validEvidenceIds.has(c.evidence_id) && c.verification !== 'hallucinated',
  )
  const contradicting = hypothesis.contradicting_evidence.filter(
    (c) => validEvidenceIds.has(c.evidence_id) && c.verification !== 'hallucinated',
  )

  const verificationById = new Map<string, CitationVerification>()
  for (const c of supporting) {
    verificationById.set(c.evidence_id, c.verification)
  }
  for (const c of contradicting) {
    if (!verificationById.has(c.evidence_id)) {
      verificationById.set(c.evidence_id, c.verification)
    }
  }
  return { supporting, contradicting, verificationById }
}

function CitationList({
  title,
  empty,
  citations,
  validEvidenceIds,
  onSelectEvidence,
}: {
  title: string
  empty?: string
  citations: VerifiedCitation[]
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: HypothesisCardProps['onSelectEvidence']
}) {
  return (
    <div className="flex flex-col gap-2">
      <FieldLabel>
        {title} ({citations.length})
      </FieldLabel>
      {citations.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {citations.map((citation) => (
            <li
              key={`${citation.evidence_id}-${citation.claim}`}
              className="flex flex-wrap items-start gap-2 text-sm"
            >
              <CitationChip
                evidenceId={citation.evidence_id}
                validEvidenceIds={validEvidenceIds}
                verification={citation.verification}
                onSelect={onSelectEvidence}
              />
              <span className="max-w-prose text-foreground">{citation.claim}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Everything below the headline; shared by the rank-1 block and the compact rows. */
function HypothesisDetails({
  hypothesis,
  validEvidenceIds,
  onSelectEvidence,
  large,
}: Omit<HypothesisCardProps, 'model'> & { large: boolean }) {
  const { supporting, contradicting, verificationById } = useCitations(hypothesis, validEvidenceIds)
  const breakdown = hypothesis.confidence_breakdown

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <FieldLabel>Mechanism</FieldLabel>
        <MechanismText
          text={hypothesis.mechanism}
          validEvidenceIds={validEvidenceIds}
          verificationById={verificationById}
          onSelectEvidence={onSelectEvidence}
          className={large ? 'max-w-prose text-lg leading-relaxed' : 'max-w-prose'}
        />
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <FieldLabel>Why cause, not correlation</FieldLabel>
          {hypothesis.causality_note ? (
            <MechanismText
              text={hypothesis.causality_note}
              validEvidenceIds={validEvidenceIds}
              verificationById={verificationById}
              onSelectEvidence={onSelectEvidence}
            />
          ) : (
            <p className="text-sm text-muted-foreground">Not reported by backend</p>
          )}
        </div>
        <div className="flex flex-col gap-1">
          <FieldLabel>Confirm by</FieldLabel>
          <p className="text-sm text-foreground">
            {hypothesis.confirm_by ?? 'Not reported by backend'}
          </p>
        </div>
      </div>

      {/* The rank-1 block leaves its breakdown to "What we don't know". */}
      {large ? null : breakdown ? (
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
            <dt className="text-xs text-muted-foreground">Contradiction penalty</dt>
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
        <p className="text-sm text-muted-foreground">
          Confidence breakdown not reported by backend
        </p>
      )}

      {hypothesis.review || hypothesis.review_note || hypothesis.corrected_service ? (
        <div className="flex flex-col gap-1 border-l-2 border-ink-muted pl-4 text-sm">
          <p className="font-bold text-foreground">Responder review</p>
          {hypothesis.review ? (
            <p className="text-xs text-muted-foreground">
              {hypothesis.review.user.name} at {formatUtcTimestamp(hypothesis.review.at)}
            </p>
          ) : null}
          {hypothesis.corrected_service || hypothesis.corrected_category ? (
            <p className="text-muted-foreground">
              Corrected to {hypothesis.corrected_service ?? 'unknown service'},{' '}
              {hypothesis.corrected_category ? humanize(hypothesis.corrected_category) : 'unknown category'}
            </p>
          ) : null}
          {hypothesis.review_note ? (
            <p className="max-w-prose text-foreground">{hypothesis.review_note}</p>
          ) : null}
        </div>
      ) : null}

      <CitationList
        title="Supporting evidence"
        empty="No verified supporting citations."
        citations={supporting}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
      />

      {contradicting.length > 0 ? (
        <CitationList
          title="Contradicting evidence"
          citations={contradicting}
          validEvidenceIds={validEvidenceIds}
          onSelectEvidence={onSelectEvidence}
        />
      ) : null}
    </div>
  )
}

/** The rank-1 hypothesis: the largest thing on the page, outlined by its status line. */
export function HypothesisCard({
  hypothesis,
  model,
  validEvidenceIds,
  onSelectEvidence,
}: HypothesisCardProps) {
  return (
    <article
      aria-label={`Hypothesis ${hypothesis.rank}`}
      className={cn('flex flex-col gap-6 p-6', HYPOTHESIS_STATUS_LINES[hypothesis.status])}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-muted-foreground">Rank {hypothesis.rank}</span>
          <HypothesisStatusTag status={hypothesis.status} />
        </div>
        <WrittenBy model={model} />
      </div>

      <div className="flex flex-col gap-1">
        <h3 translate="no" className="text-3xl font-bold text-foreground">
          {hypothesis.suspected_service}
        </h3>
        <p className="text-lg text-muted-foreground">
          {capitalize(humanize(hypothesis.fault_category))}, {hypothesis.confidence} confidence
        </p>
      </div>

      <HypothesisDetails
        hypothesis={hypothesis}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
        large
      />
    </article>
  )
}

/** Ranks 2 and below: one line each, expandable to the same details. */
export function HypothesisRow({
  hypothesis,
  model,
  validEvidenceIds,
  onSelectEvidence,
}: HypothesisCardProps) {
  return (
    <li>
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-4 gap-y-2 py-3 hover:bg-panel [&::-webkit-details-marker]:hidden">
          <ChevronRightIcon
            className="size-4 shrink-0 text-muted-foreground group-open:rotate-90"
            aria-hidden
          />
          <span className="w-14 text-sm text-muted-foreground">Rank {hypothesis.rank}</span>
          <span translate="no" className="font-bold text-foreground">
            {hypothesis.suspected_service}
          </span>
          <span className="text-sm text-muted-foreground">
            {humanize(hypothesis.fault_category)}, {hypothesis.confidence} confidence
          </span>
          <span className="ml-auto">
            <HypothesisStatusTag status={hypothesis.status} />
          </span>
        </summary>
        <div className="flex flex-col gap-4 pt-2 pb-6 pl-8">
          <WrittenBy model={model} />
          <HypothesisDetails
            hypothesis={hypothesis}
            validEvidenceIds={validEvidenceIds}
            onSelectEvidence={onSelectEvidence}
            large={false}
          />
        </div>
      </details>
    </li>
  )
}
