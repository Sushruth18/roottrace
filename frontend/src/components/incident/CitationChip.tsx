import { Fragment, type ReactNode } from 'react'
import { AlertTriangleIcon, CheckIcon, GitCommitHorizontalIcon, XIcon } from 'lucide-react'

import { useEvidenceTrigger, type SelectEvidence } from '@/lib/openEvidence'
import { useAiTimes } from '@/lib/aiTextTimes'
import { evidenceKind } from '@/lib/evidenceFormat'
import { capitalize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { CitationVerification } from '@/types/api'

const EVIDENCE_ID_REGEX = /E-[A-Z]-\d{3}/g

// The ID is always ink. The border and icon say what the citation check found.
const VERIFIED = { border: 'border-healthy', Icon: CheckIcon, tint: 'text-healthy', word: 'verified' }
const UNVERIFIED = {
  border: 'border-line-strong',
  Icon: AlertTriangleIcon,
  tint: 'text-warning',
  word: 'not verified',
}
const CONTRADICTED = { border: 'border-critical', Icon: XIcon, tint: 'text-critical', word: 'contradicts' }

const CHIP_STATES = {
  verified: VERIFIED,
  unverified: UNVERIFIED,
  contradicted: CONTRADICTED,
} as const

// A reference nobody checked: the model's own words about a change. No verdict, so no colour.
const REFERENCE = { border: 'border-line-strong', Icon: GitCommitHorizontalIcon, tint: 'text-ink-muted' }

const UNLISTED_LABEL = 'cited, not listed as supporting'

/** A contradicting citation is red either way; the icon keeps "not verified" visible. */
function chipState(verification: CitationVerification | undefined, contradicts: boolean) {
  if (!verification || verification === 'hallucinated') return null
  if (!contradicts) return CHIP_STATES[verification]
  return verification === 'unverified'
    ? { ...UNVERIFIED, border: CONTRADICTED.border, word: 'contradicts, not verified' }
    : { ...CONTRADICTED, word: 'contradicts, verified' }
}

const CHIP =
  'inline-flex h-6 shrink-0 items-center gap-1 rounded-chip border-[1.5px] px-1.5 align-baseline font-mono text-[13px] font-medium whitespace-nowrap text-ink transition-[background-color,translate] duration-[120ms] hover:bg-link-tint active:translate-y-px aria-expanded:bg-link-tint aria-expanded:outline-2 aria-expanded:outline-offset-1 aria-expanded:outline-link'

export interface CitationChipProps {
  evidenceId: string
  validEvidenceIds: ReadonlySet<string>
  /** Omit when there is no verification record for this ID. */
  verification?: CitationVerification
  /** Set for a citation listed against the hypothesis. */
  contradicts?: boolean
  /** A plain reference to an item, with no verification behind it (a considered change). */
  reference?: boolean
  onSelect: SelectEvidence
}

export function CitationChip({
  evidenceId,
  validEvidenceIds,
  verification,
  contradicts = false,
  reference = false,
  onSelect,
}: CitationChipProps) {
  const trigger = useEvidenceTrigger(evidenceId)
  if (!validEvidenceIds.has(evidenceId) || verification === 'hallucinated') {
    return null
  }

  if (reference) {
    return (
      <button
        type="button"
        {...trigger}
        translate="no"
        onClick={(event) => onSelect(evidenceId, undefined, event.currentTarget)}
        aria-label={evidenceId}
        className={cn(CHIP, REFERENCE.border)}
      >
        <REFERENCE.Icon className={cn('size-3 shrink-0', REFERENCE.tint)} aria-hidden />
        <span>{evidenceId}</span>
      </button>
    )
  }

  const state = chipState(verification, contradicts)

  return (
    <button
      type="button"
      {...trigger}
      translate="no"
      onClick={(event) => onSelect(evidenceId, verification, event.currentTarget)}
      title={state ? undefined : UNLISTED_LABEL}
      aria-label={state ? `${evidenceId}, ${state.word}` : `${evidenceId}: ${UNLISTED_LABEL}`}
      className={cn(CHIP, state ? state.border : 'border-dashed border-ink-muted')}
    >
      {state ? <state.Icon className={cn('size-3 shrink-0', state.tint)} aria-hidden /> : null}
      <span>{evidenceId}</span>
    </button>
  )
}

/** One piece of the proof: the claim in the model's words, on a card that opens the evidence. */
export function ProofCard({
  evidenceId,
  claim,
  verification,
  contradicts = false,
  onSelect,
}: Pick<CitationChipProps, 'evidenceId' | 'verification' | 'contradicts' | 'onSelect'> & { claim: string }) {
  const trigger = useEvidenceTrigger(evidenceId)
  const state = chipState(verification, contradicts)
  return (
    <button
      type="button"
      {...trigger}
      onClick={(event) => onSelect(evidenceId, verification, event.currentTarget)}
      className={cn(
        'flex size-full flex-col items-start gap-2.5 rounded-chip px-5 pt-4.5 pb-5.5 text-left transition-[translate] duration-[120ms] hover:underline hover:decoration-2 hover:underline-offset-4 active:translate-y-px aria-expanded:outline-3 aria-expanded:outline-offset-2 aria-expanded:outline-link',
        contradicts ? 'bg-coral text-on-coral' : 'bg-fog text-ink',
      )}
    >
      <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 text-[14px] leading-[1.4]">
        <span
          translate="no"
          className={cn(
            'inline-flex h-6 items-center gap-1 rounded-chip border-[1.5px] px-1.5 font-mono font-medium whitespace-nowrap',
            contradicts ? 'border-current' : state?.border,
          )}
        >
          {state ? <state.Icon className={cn('size-3 shrink-0', contradicts ? undefined : state.tint)} aria-hidden /> : null}
          {evidenceId}
        </span>
        <span>{evidenceKind(evidenceId)}</span>
        {contradicts ? <b>Against</b> : null}
        {/* Verified is the green border and the tick; anything less is written out. */}
        <span className={verification === 'unverified' ? undefined : 'sr-only'}>
          {contradicts ? (verification === 'unverified' ? 'Not verified' : 'Verified') : capitalize(state?.word ?? 'not verified')}
        </span>
      </span>
      <span className="text-[18px] leading-[1.35] font-bold wrap-anywhere">{claim}</span>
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

/** Says in words what a dashed chip is (DESIGN.md, Evidence chips). Shown only where one is on screen. */
export function UnlistedChipNote({ className }: { className?: string }) {
  return (
    <p data-unlisted-note="" className={cn('flex items-center gap-2 text-[13px] text-ink-muted', className)}>
      <span
        aria-hidden
        className="inline-block h-3.5 w-5 shrink-0 rounded-[4px] border-[1.5px] border-dashed border-ink-muted"
      />
      <span>A dashed chip is cited in the text but not listed as supporting evidence.</span>
    </p>
  )
}

interface MechanismTextProps {
  text: string
  validEvidenceIds: ReadonlySet<string>
  verificationById?: ReadonlyMap<string, CitationVerification>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
  className?: string
  /** 'p' for a paragraph (default); 'span' inside a list item or another block. */
  as?: 'p' | 'span'
  /** Every ID is a plain reference, with no verification behind it. */
  reference?: boolean
  /** An ID that is not in the evidence list stays in the text as it was written, instead of vanishing. */
  keepUnknown?: boolean
}

/**
 * Model text with evidence IDs as chips. IDs not in the evidence list (or
 * hallucinated) render as nothing; a bracket group with no chips left vanishes.
 * With `keepUnknown`, an ID that is not in the list stays as plain text instead.
 * UTC times in the text are shown in IST (`useAiTimes`, on the incident's day); the text itself is not changed.
 */
export function MechanismText({
  text,
  validEvidenceIds,
  verificationById,
  onSelectEvidence,
  className,
  as: Tag = 'p',
  reference = false,
  keepUnknown = false,
}: MechanismTextProps) {
  const aiTimes = useAiTimes()
  text = aiTimes(text)
  const nodes: ReactNode[] = []
  let lastIndex = 0

  for (const match of text.matchAll(ID_RUN_REGEX)) {
    const run = match[0]
    const index = match.index ?? 0
    let before = text.slice(lastIndex, index)

    const chips: ReactNode[] = []
    let known = 0
    for (const idMatch of run.matchAll(new RegExp(ID_SOURCE, 'g'))) {
      const id = idMatch[0]
      const verification = verificationById?.get(id)
      if (validEvidenceIds.has(id) && verification !== 'hallucinated') {
        known += 1
        chips.push(
          <CitationChip
            key={`${id}-${index}-${idMatch.index}`}
            evidenceId={id}
            validEvidenceIds={validEvidenceIds}
            verification={verification}
            reference={reference}
            onSelect={onSelectEvidence}
          />,
        )
      } else if (keepUnknown) {
        chips.push(<span key={`${id}-${index}-${idMatch.index}`} translate="no">{id}</span>)
      }
    }

    // Nothing in this run is an item we have: leave it exactly as written, brackets and all.
    if (keepUnknown && known === 0) {
      nodes.push(text.slice(lastIndex, index) + run)
      lastIndex = index + run.length
      continue
    }

    // "rose (E-M-001)." with nothing to show reads "rose." rather than "rose ."
    const bracketed = run.startsWith('[') || run.startsWith('(')
    if (chips.length === 0 && bracketed) {
      before = before.replace(/\s+$/, '')
    }
    if (before) nodes.push(before)
    // Punctuation right after the run stays on the line of its last chip, never alone at a line start.
    const trailing = chips.length > 0 ? (/^[.,;:!?)\]]+/.exec(text.slice(index + run.length))?.[0] ?? '') : ''
    chips.forEach((chip, i) => {
      if (i > 0) nodes.push(' ')
      nodes.push(
        trailing && i === chips.length - 1 ? (
          <span key={`keep-${index}`} data-keep-with-chip="" className="whitespace-nowrap">
            {chip}
            {trailing}
          </span>
        ) : (
          chip
        ),
      )
    })

    lastIndex = index + run.length + trailing.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }

  return (
    <Tag className={cn('text-sm leading-relaxed wrap-anywhere text-foreground', className)}>
      {nodes.map((node, i) => (
        <Fragment key={i}>{node}</Fragment>
      ))}
    </Tag>
  )
}
