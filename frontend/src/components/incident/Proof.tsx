import { useId, useState } from 'react'

import { ProofCard } from '@/components/incident/CitationChip'
import { WhyBelieved } from '@/components/incident/HypothesisCard'
import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { citationsOf } from '@/lib/citations'
import type { CitationVerification, HypothesisView } from '@/types/api'

/** Supporting citations shown until "Show all". Contradicting ones are never held back. */
const SUPPORTING_SHOWN = 3

/** What the answer rests on: a card per citation, then why it is believed. */
export function Proof({
  hypothesis,
  validEvidenceIds,
  onSelectEvidence,
  fromRun = null,
}: {
  hypothesis: HypothesisView
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification, opener?: HTMLElement) => void
  /** Which run this is from, when it is not the latest. */
  fromRun?: string | null
}) {
  const headingId = useId()
  const listId = useId()
  const aiTimes = useAiTimes()
  const [all, setAll] = useState(false)
  const { supporting, contradicting } = citationsOf(hypothesis, validEvidenceIds)
  const cards = [
    ...(all ? supporting : supporting.slice(0, SUPPORTING_SHOWN)).map((citation) => ({ citation, against: false })),
    ...contradicting.map((citation) => ({ citation, against: true })),
  ]

  return (
    <Band as="section" tone="paper" aria-labelledby={headingId}>
      <StreetColumn className="flex flex-col gap-6 pt-14 pb-15 max-[901px]:pt-11 max-[901px]:pb-12">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2">
          <h2 id={headingId} className="type-street-heading">
            The proof
          </h2>
          <p className="text-base">
            {supporting.length} supporting, {contradicting.length} against
          </p>
        </div>
        {fromRun ? <p className="text-base font-bold">{fromRun}</p> : null}
        {supporting.length === 0 ? (
          <p className="text-base text-ink-muted">No verified supporting citations.</p>
        ) : null}
        {cards.length > 0 ? (
          <ul
            id={listId}
            className="grid grid-cols-4 gap-4 max-[1100px]:grid-cols-2 max-[600px]:grid-cols-1"
          >
            {cards.map(({ citation, against }) => (
              <li key={`${against}-${citation.evidence_id}-${citation.claim}`} className="min-w-0">
                <ProofCard
                  evidenceId={citation.evidence_id}
                  claim={aiTimes(citation.claim)}
                  verification={citation.verification}
                  contradicts={against}
                  onSelect={onSelectEvidence}
                />
              </li>
            ))}
          </ul>
        ) : null}
        {supporting.length > SUPPORTING_SHOWN ? (
          <Button
            type="button"
            variant="line"
            size="street"
            className="self-start"
            aria-expanded={all}
            aria-controls={listId}
            onClick={() => setAll((open) => !open)}
          >
            {all ? `Show first ${SUPPORTING_SHOWN}` : `Show all ${supporting.length}`}
          </Button>
        ) : null}
        <WhyBelieved
          hypothesis={hypothesis}
          validEvidenceIds={validEvidenceIds}
          onSelectEvidence={onSelectEvidence}
        />
      </StreetColumn>
    </Band>
  )
}
