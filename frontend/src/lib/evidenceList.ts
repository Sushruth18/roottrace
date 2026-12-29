/** Reading the evidence list: stepping through it, and what the answer's citations say about an item. */

import type { HypothesisView } from '@/types/api'

/** The ID one step along the list, or null past either end (no wrapping). */
export function stepEvidence(items: readonly { id: string }[], id: string, step: 1 | -1): string | null {
  const index = items.findIndex((item) => item.id === id)
  return index < 0 ? null : (items[index + step]?.id ?? null)
}

export function citationsOf(hypotheses: HypothesisView[], id: string) {
  return hypotheses.flatMap((hypothesis) =>
    [
      ...hypothesis.supporting_evidence.map((c) => ({ ...c, contradicts: false })),
      ...hypothesis.contradicting_evidence.map((c) => ({ ...c, contradicts: true })),
    ]
      .filter((c) => c.evidence_id === id)
      .map((c) => ({
        ...c,
        rank: hypothesis.rank,
        service: hypothesis.suspected_service,
        category: hypothesis.fault_category,
        // "contradicted" is a contradiction the check upheld.
        passed: c.verification === 'verified' || c.verification === 'contradicted',
      })),
  )
}
