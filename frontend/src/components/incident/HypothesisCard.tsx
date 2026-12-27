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
import { citationsOf } from '@/lib/citations'
import { goToReviewBlock, hasReviewControls } from '@/lib/reviewBlock'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import { ANSWER_LINES, TRUST_LINES, answerOf, type Answer } from '@/lib/trustLine'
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
    <span className="text-[15px] text-ink-muted">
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
    return <p className="text-base text-ink-muted">Confidence breakdown not reported by backend</p>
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
    <dl aria-label="Confidence breakdown" className="flex flex-wrap gap-x-8 gap-y-3">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt className="text-[14px] text-ink-muted">{label}</dt>
          <dd className="text-[17px] font-bold text-ink">{value}</dd>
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
        <p className="text-base text-ink-muted">{empty}</p>
      ) : (
        <ul id={listId} className="flex flex-col gap-1.5">
          {shown.map((citation) => (
            <li
              key={`${citation.evidence_id}-${citation.claim}`}
              className="flex items-baseline gap-2.5 text-base leading-[1.4]"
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
          className="self-start rounded-control px-1.5 py-0.5 text-[14px] font-bold text-link underline-offset-4 hover:underline"
        >
          {all ? `Show first ${collapseAfter}` : `Show all ${citations.length}`}
        </button>
      ) : null}
    </div>
  )
}

/** The confidence breakdown, why it is a cause, and what would confirm it. */
export function WhyBelieved({
  hypothesis,
  validEvidenceIds,
  onSelectEvidence,
  noteShown = false,
}: Omit<HypothesisProps, 'model' | 'incidentId'> & {
  /** The dashed chips are already explained above. */
  noteShown?: boolean
}) {
  const aiTimes = useAiTimes()
  const { verificationById } = citationsOf(hypothesis, validEvidenceIds)
  return (
    <>
      <Breakdown breakdown={hypothesis.confidence_breakdown} />
      <div className="grid gap-x-10 gap-y-4 sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-1">
          <FieldLabel>Why cause, not correlation</FieldLabel>
          {hypothesis.causality_note ? (
            <>
              <MechanismText
                text={hypothesis.causality_note}
                validEvidenceIds={validEvidenceIds}
                verificationById={verificationById}
                onSelectEvidence={onSelectEvidence}
                className="max-w-[60ch] text-base"
              />
              {!noteShown && hasUnlistedChip(hypothesis.causality_note, validEvidenceIds, verificationById) ? (
                <UnlistedChipNote />
              ) : null}
            </>
          ) : (
            <p className="text-base text-ink-muted">Not reported by backend</p>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-1">
          <FieldLabel>Confirm by</FieldLabel>
          <p className="max-w-[60ch] text-base wrap-anywhere text-ink">
            {hypothesis.confirm_by ? aiTimes(hypothesis.confirm_by) : 'Not reported by backend'}
          </p>
        </div>
      </div>
    </>
  )
}

/** What a person said about it, when somebody has. */
function ResponderReview({ hypothesis }: { hypothesis: HypothesisView }) {
  if (!hypothesis.review && !hypothesis.review_note && !hypothesis.corrected_service) return null
  return (
    <div className="flex flex-col gap-1 border-l-3 border-ink-muted pl-4 text-base">
      <p className="font-bold text-ink">Responder review</p>
      {hypothesis.review ? (
        <p className="text-[14px] text-ink-muted">
          {hypothesis.review.user.name} at {formatIstDateTime(hypothesis.review.at)}
        </p>
      ) : null}
      {hypothesis.corrected_service || hypothesis.corrected_category ? (
        <p className="text-ink-muted">
          Corrected to {hypothesis.corrected_service ?? 'unknown service'},{' '}
          {hypothesis.corrected_category ? humanize(hypothesis.corrected_category) : 'unknown category'}
        </p>
      ) : null}
      {hypothesis.review_note ? (
        <p className="max-w-prose wrap-anywhere text-ink">{hypothesis.review_note}</p>
      ) : null}
    </div>
  )
}

/** The answer: the rank-1 hypothesis on its dark band. What supports it is in the proof below (Proof.tsx). */
export function HypothesisCard({
  incidentId,
  hypothesis,
  model,
  total,
  validEvidenceIds,
  onSelectEvidence,
  readOnly = false,
  closing = false,
  label,
  heading,
}: HypothesisProps & {
  total: number
  /** An earlier run's answer, kept for reference: no Review button and no review controls. */
  readOnly?: boolean
  /** It has just arrived: its trust line closes once. */
  closing?: boolean
  /** The answer's accessible name; "Hypothesis <rank>" by default. */
  label?: string
  /** A line above the answer, such as which run it is from. */
  heading?: React.ReactNode
}) {
  const answer: Answer = answerOf(hypothesis)
  const { status } = hypothesis
  const muted = TRUST_LINES[status].mutedText
  const article = useRef<HTMLElement>(null)
  const { verificationById } = citationsOf(hypothesis, validEvidenceIds)
  const text = { validEvidenceIds, verificationById, onSelectEvidence }
  const split = splitLede(hypothesis.mechanism)
  const lede = cn('max-w-[27em] text-[20px] leading-normal', muted && 'text-ink-muted')

  return (
    <article
      ref={article}
      aria-label={label ?? `Hypothesis ${hypothesis.rank}`}
      data-status={status}
      className="@container flex min-w-0 flex-col gap-4.5"
    >
      {heading}

      <div>
        <p className="text-[22px] leading-[1.4] font-bold text-ink">{ANSWER_LINES[status]}</p>
        <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
          {/* As wide as the name, which stands on its trust line. */}
          <div className="min-w-0">
            <h2
              translate="no"
              className={cn(
                'type-display pb-2 wrap-anywhere',
                muted ? 'text-ink-muted' : status === 'unsupported' ? 'text-ink' : 'text-glow',
              )}
            >
              {answer.service}
            </h2>
            <TrustLine status={status} closing={closing} />
          </div>
          {answer.struckService ? (
            <Struck className="text-[28px] wrap-anywhere">{answer.struckService}</Struck>
          ) : null}
        </div>
        <p className="mt-4 text-[20px] leading-[1.4] font-bold text-ink">
          <span>{categoryName(answer.category)}</span>
          {answer.struckCategory ? (
            <>
              {' '}
              <Struck className="text-[17px]">{categoryName(answer.struckCategory)}</Struck>
            </>
          ) : null}
          . <span>{capitalize(hypothesis.confidence)} confidence</span>.
        </p>
      </div>

      {split ? (
        // The first sentence is the lede; the rest follows in full at body size.
        <div className="flex flex-col gap-2">
          <MechanismText {...text} text={split.first} className={lede} />
          <MechanismText
            {...text}
            text={split.rest}
            className={cn('max-w-[62ch] text-base leading-normal', muted && 'text-ink-muted')}
          />
        </div>
      ) : (
        <MechanismText {...text} text={hypothesis.mechanism} className={lede} />
      )}
      {hasUnlistedChip(hypothesis.mechanism, validEvidenceIds, verificationById) ? (
        <UnlistedChipNote className="-mt-2" />
      ) : null}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[15px] text-ink">
        <StatusTag status={status} />
        <span>
          Rank {hypothesis.rank} of {total}
        </span>
        <WrittenBy model={model} />
        {!readOnly && hasReviewControls(hypothesis) ? (
          <button
            type="button"
            onClick={() => goToReviewBlock(article.current)}
            className="rounded-control px-1.5 py-0.5 font-bold text-link underline-offset-4 hover:underline"
          >
            Review
          </button>
        ) : null}
      </div>

      <ResponderReview hypothesis={hypothesis} />

      {readOnly ? null : (
        <ReviewBar key={hypothesis.id} incidentId={incidentId} hypothesis={hypothesis} last />
      )}
    </article>
  )
}

/** Everything about a rank 2+ hypothesis, in its opened row. */
function HypothesisBody({
  hypothesis,
  validEvidenceIds,
  onSelectEvidence,
}: Omit<HypothesisProps, 'model' | 'incidentId'>) {
  const { supporting, contradicting, verificationById } = citationsOf(hypothesis, validEvidenceIds)
  // One note, under the first paragraph that has a dashed chip.
  const unlisted = hasUnlistedChip(hypothesis.mechanism, validEvidenceIds, verificationById)

  return (
    <div className="flex flex-col gap-4">
      <MechanismText
        text={hypothesis.mechanism}
        validEvidenceIds={validEvidenceIds}
        verificationById={verificationById}
        onSelectEvidence={onSelectEvidence}
        className={cn('max-w-prose text-base', TRUST_LINES[hypothesis.status].mutedText && 'text-ink-muted')}
      />
      {unlisted ? <UnlistedChipNote className="-mt-2" /> : null}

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
      <WhyBelieved
        hypothesis={hypothesis}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
        noteShown={unlisted}
      />
      <ResponderReview hypothesis={hypothesis} />
    </div>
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
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3.5 gap-y-2 py-3 text-base [&::-webkit-details-marker]:hidden">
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
          />
          <ReviewBar key={hypothesis.id} incidentId={incidentId} hypothesis={hypothesis} />
        </div>
      </details>
    </li>
  )
}
