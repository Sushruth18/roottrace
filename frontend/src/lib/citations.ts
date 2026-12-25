import type { CitationVerification, HypothesisView, VerifiedCitation } from '@/types/api'

/** Citations the checker knows about, and how each ID in the prose should look. */
export function citationsOf(hypothesis: HypothesisView, validEvidenceIds: ReadonlySet<string>) {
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
