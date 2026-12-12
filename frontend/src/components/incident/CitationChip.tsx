import { Fragment, type ReactNode } from 'react'
import { AlertTriangleIcon } from 'lucide-react'

import { cn } from '@/lib/utils'
import type { CitationVerification } from '@/types/api'

const EVIDENCE_ID_REGEX = /E-[A-Z]-\d{3}/g

// Outlines on the ground colour: critical text on a tint or panel falls below AA.
const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy text-healthy',
  contradicted: 'border-critical text-critical',
  unverified: 'border-rule bg-muted text-muted-foreground',
  hallucinated: '',
}

// An ID the text mentions that has no verification record: neither a pass nor a warning.
const UNLISTED_STYLE = 'border-dashed border-ink-muted bg-transparent text-foreground'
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
        'inline-flex items-center gap-1 rounded-sm border px-1.5 py-px align-baseline font-mono text-xs underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring',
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

// One evidence ID, or a bracketed run of them: "[E-L-001, E-M-006]" or "(E-V-001)".
// The brackets and separators are dropped and each ID becomes its own chip.
const ID_SOURCE = EVIDENCE_ID_REGEX.source
const ID_RUN_REGEX = new RegExp(
  `\\[\\s*${ID_SOURCE}(?:\\s*[,;]\\s*(?:and\\s+)?${ID_SOURCE})*\\s*\\]` +
    `|\\(\\s*${ID_SOURCE}(?:\\s*[,;]\\s*(?:and\\s+)?${ID_SOURCE})*\\s*\\)` +
    `|${ID_SOURCE}`,
  'g',
)

interface MechanismTextProps {
  text: string
  validEvidenceIds: ReadonlySet<string>
  verificationById?: ReadonlyMap<string, CitationVerification>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
  className?: string
  /** 'p' for a paragraph (default); 'span' inside a list item or another block. */
  as?: 'p' | 'span'
}

/**
 * Model text with evidence IDs as chips. IDs not in the evidence list (or
 * hallucinated) render as nothing; a bracket group with no chips left vanishes.
 */
export function MechanismText({
  text,
  validEvidenceIds,
  verificationById,
  onSelectEvidence,
  className,
  as: Tag = 'p',
}: MechanismTextProps) {
  const nodes: ReactNode[] = []
  let lastIndex = 0

  for (const match of text.matchAll(ID_RUN_REGEX)) {
    const run = match[0]
    const index = match.index ?? 0
    let before = text.slice(lastIndex, index)

    const chips: ReactNode[] = []
    for (const idMatch of run.matchAll(new RegExp(ID_SOURCE, 'g'))) {
      const id = idMatch[0]
      const verification = verificationById?.get(id)
      if (validEvidenceIds.has(id) && verification !== 'hallucinated') {
        chips.push(
          <CitationChip
            key={`${id}-${index}-${idMatch.index}`}
            evidenceId={id}
            validEvidenceIds={validEvidenceIds}
            verification={verification}
            onSelect={onSelectEvidence}
          />,
        )
      }
    }

    // "rose (E-M-001)." with nothing to show reads "rose." rather than "rose ."
    const bracketed = run.startsWith('[') || run.startsWith('(')
    if (chips.length === 0 && bracketed) {
      before = before.replace(/\s+$/, '')
    }
    if (before) nodes.push(before)
    chips.forEach((chip, i) => {
      if (i > 0) nodes.push(' ')
      nodes.push(chip)
    })

    lastIndex = index + run.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }

  return (
    <Tag className={cn('text-sm leading-relaxed text-foreground', className)}>
      {nodes.map((node, i) => (
        <Fragment key={i}>{node}</Fragment>
      ))}
    </Tag>
  )
}
