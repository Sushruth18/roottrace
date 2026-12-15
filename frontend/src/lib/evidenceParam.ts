/** The ?ev= link: the evidence item the drawer is open on (DESIGN.md, Evidence drawer). */

const EVIDENCE_ID = /^E-[A-Z]-\d{3}$/

/** The ID in the URL, or null. The value ends up in an API path, so only the contract's shape passes. */
export function readEvidenceParam(params: URLSearchParams): string | null {
  const value = params.get('ev')
  return value !== null && EVIDENCE_ID.test(value) ? value : null
}

/** A copy of the parameters with ev set, or removed for null. */
export function withEvidenceParam(params: URLSearchParams, id: string | null): URLSearchParams {
  const next = new URLSearchParams(params)
  if (id === null) next.delete('ev')
  else next.set('ev', id)
  return next
}
