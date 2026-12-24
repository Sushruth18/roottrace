import { ChevronRightIcon } from 'lucide-react'
import { useId, useRef, useState } from 'react'

import {
  CitationChip,
  MechanismText,
  UnlistedChipNote,
} from '@/components/incident/CitationChip'
import { ReviewBar } from '@/components/incident/ReviewBar'
import { StatusTag, TrustLine } from '@/components/incident/TrustLine'
import { FieldLabel } from '@/components/layout/Section'
import { useAiTimes } from '@/lib/aiTextTimes'
import { goToReviewBlock, hasReviewControls } from '@/lib/reviewBlock'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import { TRUST_LINES, answerOf, type Answer } from '@/lib/trustLine'
import { splitLede } from '@/lib/ledeSplit'
import { hasUnlistedChip } from '@/lib/unlistedChip'
import { cn } from '@/lib/utils'
import type {
  CitationVerification,
  ConfidenceBreakdown,
  HypothesisView,
  VerifiedCitation,
} from '@/types/api'

type OnSelectEvidence = (evidenceId: string, verification?: CitationVerification) => void

interface HypothesisProps {
  incidentId: string
  hypothesis: HypothesisView
  model: string | null
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: OnSelectEvidence
}

export function WrittenBy({ model }: { model: string | null }) {
  return (
    <span className="text-[13px] text-ink-muted">
      {model ? `Written by ${model}` : 'Model not reported'}
    </span>
  )
}

/** The model's original value next to a person's correction. */
function Struck({ children, className }: { children: string; className?: string }) {
  return (
    <s className={cn('font-normal text-ink-muted decoration-2', className)}>
      <span className="sr-only">Model's original: </span>
      {children}
    </s>
  )
}

const categoryName = (category: string) => capitalize(humanize(category))

function Breakdown({ breakdown }: { breakdown: ConfidenceBreakdown | null }) {
  if (!breakdown) {
    return <p className="text-sm text-ink-muted">Confidence breakdown not reported by backend</p>
  }
  const percent = (share: number) => `${Math.round(share * 100)}%`
  const rows = [
    ['Verified share', percent(breakdown.verified_share)],
    ['Agreement', percent(breakdown.scorer_agreement)],
    ['Coverage', percent(breakdown.coverage)],
    ['Contradiction penalty', percent(breakdown.contradiction_penalty)],
    ["Model's own label", breakdown.model_label],
  ]
  return (
    <dl aria-label="Confidence breakdown" className="flex flex-wrap gap-x-6 gap-y-2">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt className="text-[13px] text-ink-muted">{label}</dt>
          <dd className="text-[15px] font-bold text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Supporting evidence shows this many items until "Show all" is pressed. */
const SUPPORTING_SHOWN = 3

function CitationList({
  title,
  empty,
  citations,
  contradicts = false,
  collapseAfter,
  validEvidenceIds,
  onSelectEvidence,
}: {
  title: string
  empty?: string
  citations: VerifiedCitation[]
  contradicts?: boolean
  /** Show only this many until the reader asks for all. Omit to never collapse. */
  collapseAfter?: number
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: OnSelectEvidence
}) {
  const aiTimes = useAiTimes()
  const [all, setAll] = useState(false)
  const listId = useId()
  const collapsible = collapseAfter !== undefined && citations.length > collapseAfter
  const shown = collapsible && !all ? citations.slice(0, collapseAfter) : citations
  return (
    <div className="flex flex-col gap-2">
      <FieldLabel>
        {title} ({citations.length})
      </FieldLabel>
      {citations.length === 0 ? (
        <p className="text-sm text-ink-muted">{empty}</p>
      ) : (
        <ul id={listId} className="flex flex-col gap-1.5">
          {shown.map((citation) => (
            <li
              key={`${citation.evidence_id}-${citation.claim}`}
              className="flex items-baseline gap-2.5 text-[15px] leading-[1.4]"
            >
              <CitationChip
                evidenceId={citation.evidence_id}
                validEvidenceIds={validEvidenceIds}
                verification={citation.verification}
                contradicts={contradicts}
                onSelect={onSelectEvidence}
              />
              <span className="max-w-[70ch] min-w-0 wrap-anywhere text-ink">{aiTimes(citation.claim)}</span>
            </li>
          ))}
        </ul>
      )}
      {collapsible ? (
        <button
          type="button"
          aria-expanded={all}
          aria-controls={listId}
          onClick={() => setAll((open) => !open)}
          className="self-start rounded-control px-1.5 py-0.5 text-[13px] font-bold text-link underline-offset-4 hover:underline"
        >
          {all ? `Show first ${collapseAfter}` : `Show all ${citations.length}`}
        </button>
      ) : null}
    </div>
  )
}

/** Citations the checker knows about, and how each ID in the prose should look. */
function citationsOf(hypothesis: HypothesisView, validEvidenceIds: ReadonlySet<string>) {
  const known = (c: VerifiedCitation) =>
    validEvidenceIds.has(c.evidence_id) && c.verification !== 'hallucinated'
  const supporting = hypothesis.supporting_evidence.filter(known)
  const contradicting = hypothesis.contradicting_evidence.filter(known)

  const verificationById = new Map<string, CitationVerification>()
  // An ID on both sides reads as the contradiction in the prose: never green there.
  for (const c of [...supporting, ...contradicting]) {
    if (!verificationById.has(c.evidence_id) || c.verification === 'contradicted') {
      verificationById.set(c.evidence_id, c.verification)
    }
  }
  return { supporting, contradicting, verificationById }
}

/** The lede, then why it is believed; shared by the answer tile and the rank 2+ rows. */
function HypothesisBody({
  hypothesis,
  validEvidenceIds,
  onSelectEvidence,
  large,
}: Omit<HypothesisProps, 'model' | 'incidentId'> & { large: boolean }) {
  const { supporting, contradicting, verificationById } = citationsOf(hypothesis, validEvidenceIds)
  const muted = TRUST_LINES[hypothesis.status].mutedText
  const text = { validEvidenceIds, verificationById, onSelectEvidence }
  // One note, under the first paragraph that has a dashed chip.
  const ledeUnlisted = hasUnlistedChip(hypothesis.mechanism, validEvidenceIds, verificationById)
  // Only the answer tile has a lede to split.
  const split = large ? splitLede(hypothesis.mechanism) : null
  const causalityUnlisted =
    !ledeUnlisted && hasUnlistedChip(hypothesis.causality_note, validEvidenceIds, verificationById)

  return (
    <div className="flex flex-col gap-4">
      {split ? (
        // The first sentence is the lede; the rest follows in full at body size.
        <div className="flex flex-col gap-1.5">
          <MechanismText
            {...text}
            text={split.first}
            className={cn('max-w-[62ch] text-[20px] leading-[1.45] font-[450]', muted && 'text-ink-muted')}
          />
          <MechanismText
            {...text}
            text={split.rest}
            className={cn('max-w-[70ch] text-[15px] leading-normal', muted && 'text-ink-muted')}
          />
        </div>
      ) : (
        <MechanismText
          {...text}
          text={hypothesis.mechanism}
          className={cn(
            large
              ? 'max-w-[62ch] text-[20px] leading-[1.45] font-[450]'
              : 'max-w-prose text-[15px]',
            muted && 'text-ink-muted',
          )}
        />
      )}
      {ledeUnlisted ? <UnlistedChipNote className="-mt-2" /> : null}

      <CitationList
        title="Supporting evidence"
        empty="No verified supporting citations."
        citations={supporting}
        collapseAfter={SUPPORTING_SHOWN}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
      />
      {contradicting.length > 0 ? (
        <CitationList
          title="Contradicting evidence"
          citations={contradicting}
          contradicts
          validEvidenceIds={validEvidenceIds}
          onSelectEvidence={onSelectEvidence}
        />
      ) : null}

      <Breakdown breakdown={hypothesis.confidence_breakdown} />

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-1">
          <FieldLabel>Why cause, not correlation</FieldLabel>
          {hypothesis.causality_note ? (
            <>
              <MechanismText {...text} text={hypothesis.causality_note} />
              {causalityUnlisted ? <UnlistedChipNote /> : null}
            </>
          ) : (
            <p className="text-sm text-ink-muted">Not reported by backend</p>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-1">
          <FieldLabel>Confirm by</FieldLabel>
          <p className="text-sm wrap-anywhere text-ink">
            {hypothesis.confirm_by ?? 'Not reported by backend'}
          </p>
        </div>
      </div>

      {hypothesis.review || hypothesis.review_note || hypothesis.corrected_service ? (
        <div className="flex flex-col gap-1 border-l-2 border-ink-muted pl-4 text-sm">
          <p className="font-bold text-ink">Responder review</p>
          {hypothesis.review ? (
            <p className="text-[13px] text-ink-muted">
              {hypothesis.review.user.name} at {formatIstDateTime(hypothesis.review.at)}
            </p>
          ) : null}
          {hypothesis.corrected_service || hypothesis.corrected_category ? (
            <p className="text-ink-muted">
              Corrected to {hypothesis.corrected_service ?? 'unknown service'},{' '}
              {hypothesis.corrected_category
                ? humanize(hypothesis.corrected_category)
                : 'unknown category'}
            </p>
          ) : null}
          {hypothesis.review_note ? (
            <p className="max-w-prose wrap-anywhere text-ink">{hypothesis.review_note}</p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/** The answer: the rank-1 hypothesis, the largest tile, outlined by its trust line. */
export function HypothesisCard({
  incidentId,
  hypothesis,
  model,
  total,
  validEvidenceIds,
  onSelectEvidence,
  readOnly = false,
  label,
  heading,
  children,
}: HypothesisProps & {
  total: number
  /** An earlier run's answer, kept for reference: no Review button and no review controls. */
  readOnly?: boolean
  /** The tile's accessible name; "Hypothesis <rank>" by default. */
  label?: string
  /** A line above the meta row, such as which run this answer is from. */
  heading?: React.ReactNode
  children?: React.ReactNode
}) {
  const answer: Answer = answerOf(hypothesis)
  const muted = TRUST_LINES[hypothesis.status].mutedText
  const tile = useRef<HTMLElement>(null)

  return (
    <article
      ref={tile}
      aria-label={label ?? `Hypothesis ${hypothesis.rank}`}
      data-status={hypothesis.status}
      className="relative flex h-full min-w-0 flex-col gap-4 rounded-tile bg-tile p-6"
    >
      <TrustLine status={hypothesis.status} />

      {heading}

      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[13px] font-bold text-ink">
          Rank {hypothesis.rank} of {total}
        </span>
        <StatusTag status={hypothesis.status} />
        <WrittenBy model={model} />
        {!readOnly && hasReviewControls(hypothesis) ? (
          <button
            type="button"
            onClick={() => goToReviewBlock(tile.current)}
            className="ml-auto rounded-control px-1.5 py-0.5 text-[13px] font-bold text-link underline-offset-4 hover:underline"
          >
            Review
          </button>
        ) : null}
      </div>

      <div className="-mt-1 flex flex-wrap items-end gap-x-5 gap-y-1">
        <h2
          translate="no"
          className={cn('type-display min-w-0 wrap-anywhere', muted ? 'text-ink-muted' : 'text-ink')}
        >
          {answer.service}
        </h2>
        {answer.struckService ? (
          <Struck className="text-[28px] wrap-anywhere">{answer.struckService}</Struck>
        ) : null}
        <p className="text-[17px] font-bold text-ink">
          {categoryName(answer.category)}
          {answer.struckCategory ? (
            <>
              {' '}
              <Struck className="text-[15px]">{categoryName(answer.struckCategory)}</Struck>
            </>
          ) : null}
          <span className="block text-[15px] font-normal text-ink-muted">
            {capitalize(hypothesis.confidence)} confidence
          </span>
        </p>
      </div>

      <HypothesisBody
        hypothesis={hypothesis}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
        large
      />

      {children}

      {readOnly ? null : (
        <ReviewBar key={hypothesis.id} incidentId={incidentId} hypothesis={hypothesis} last />
      )}
    </article>
  )
}

/** Ranks 2 and below: one line each, expandable to the same detail and the same review buttons. */
export function HypothesisRow({
  incidentId,
  hypothesis,
  model,
  validEvidenceIds,
  onSelectEvidence,
}: HypothesisProps) {
  const answer = answerOf(hypothesis)

  return (
    <li>
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3.5 gap-y-2 py-2 text-[15px] [&::-webkit-details-marker]:hidden">
          <ChevronRightIcon
            className="size-4 shrink-0 text-ink-muted group-open:rotate-90"
            aria-hidden
          />
          <span className="text-ink-muted">Rank {hypothesis.rank}</span>
          <span translate="no" className="text-[17px] font-bold wrap-anywhere text-ink">
            {answer.service}
          </span>
          {answer.struckService ? <Struck>{answer.struckService}</Struck> : null}
          <span className="text-ink">{categoryName(answer.category)}</span>
          {answer.struckCategory ? <Struck>{categoryName(answer.struckCategory)}</Struck> : null}
          <span className="text-ink-muted">{capitalize(hypothesis.confidence)} confidence</span>
          <span className="ml-auto">
            <StatusTag status={hypothesis.status} />
          </span>
        </summary>
        <div className="flex flex-col gap-5 pt-3 pb-4">
          <WrittenBy model={model} />
          <HypothesisBody
            hypothesis={hypothesis}
            validEvidenceIds={validEvidenceIds}
            onSelectEvidence={onSelectEvidence}
            large={false}
          />
          <ReviewBar key={hypothesis.id} incidentId={incidentId} hypothesis={hypothesis} />
        </div>
      </details>
    </li>
  )
}
