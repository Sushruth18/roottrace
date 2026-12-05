import { Fragment, type ReactNode } from 'react'
import { AlertTriangleIcon } from 'lucide-react'

import { cn } from '@/lib/utils'
import type { CitationVerification } from '@/types/api'

const EVIDENCE_ID_REGEX = /E-[A-Z]-\d{3}/g

const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy/50 bg-healthy/10 text-healthy hover:bg-healthy/20',
  contradicted: 'border-critical/50 bg-critical/10 text-critical hover:bg-critical/20',
  unverified: 'border-border bg-muted text-muted-foreground hover:bg-surface-raised',
  hallucinated: '',
}

// An ID the text mentions that has no verification record: neither a pass nor a warning.
const UNLISTED_STYLE =
  'border-dashed border-border bg-transparent text-foreground hover:bg-surface-raised'
const UNLISTED_LABEL = 'cited, not listed as supporting'

export interface CitationChipProps {
  evidenceId: string
  validEvidenceIds: ReadonlySet<string>
  /** Omit when there is no verification record for this ID. */
  verification?: CitationVerification
  onSelect: (evidenceId: string, verification?: CitationVerification) => void
}

export function CitationChip({
  evidenceId,
  validEvidenceIds,
  verification,
  onSelect,
}: CitationChipProps) {
  if (!validEvidenceIds.has(evidenceId) || verification === 'hallucinated') {
    return null
  }

  return (
    <button
      type="button"
      onClick={() => onSelect(evidenceId, verification)}
      title={verification ? undefined : UNLISTED_LABEL}
      aria-label={verification ? undefined : `${evidenceId}: ${UNLISTED_LABEL}`}
      className={cn(
        'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
        verification ? VERIFICATION_STYLES[verification] : UNLISTED_STYLE,
      )}
    >
      {verification === 'unverified' ? (
        <AlertTriangleIcon className="size-3 shrink-0" aria-hidden />
      ) : null}
      <span>{evidenceId}</span>
    </button>
  )
}

interface MechanismTextProps {
  text: string
  validEvidenceIds: ReadonlySet<string>
  verificationById?: ReadonlyMap<string, CitationVerification>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function MechanismText({
  text,
  validEvidenceIds,
  verificationById,
  onSelectEvidence,
}: MechanismTextProps) {
  const nodes: ReactNode[] = []
  let lastIndex = 0
  const regex = new RegExp(EVIDENCE_ID_REGEX.source, 'g')

  for (const match of text.matchAll(regex)) {
    const id = match[0]
    const index = match.index ?? 0

    if (index > lastIndex) {
      nodes.push(text.slice(lastIndex, index))
    }

    const verification = verificationById?.get(id)
    if (validEvidenceIds.has(id) && verification !== 'hallucinated') {
      nodes.push(
        <CitationChip
          key={`${id}-${index}`}
          evidenceId={id}
          validEvidenceIds={validEvidenceIds}
          verification={verification}
          onSelect={onSelectEvidence}
        />,
      )
    }

    lastIndex = index + id.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }

  return (
    <p className="text-sm leading-relaxed text-foreground">
      {nodes.map((node, i) => (
        <Fragment key={i}>{node}</Fragment>
      ))}
    </p>
  )
}
