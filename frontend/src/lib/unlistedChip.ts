import type { CitationVerification } from '@/types/api'

const EVIDENCE_ID = /E-[A-Z]-\d{3}/g

/**
 * True when `text` will show at least one dashed chip (MechanismText): an ID in the evidence list with no
 * verification record, so it is cited in the prose but not listed as a citation.
 */
export function hasUnlistedChip(
  text: string | null | undefined,
  validEvidenceIds: ReadonlySet<string>,
  verificationById?: ReadonlyMap<string, CitationVerification>,
): boolean {
  if (!text) return false
  for (const match of text.matchAll(EVIDENCE_ID)) {
    if (validEvidenceIds.has(match[0]) && !verificationById?.has(match[0])) return true
  }
  return false
}
