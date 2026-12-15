import { CitationChip, MechanismText } from '@/components/incident/CitationChip'
import { Tile } from '@/components/incident/Tile'
import { StateNote } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import type { CitationVerification, ConsideredChangeView, Verdict } from '@/types/api'

const VERDICT_STYLES: Record<Verdict, string> = {
  likely_causal: 'border-transparent bg-critical-tint text-critical-text',
  coincidental: 'border-line-strong text-ink',
  insufficient_evidence: 'border-transparent bg-warning-tint text-warning-text',
}

const VERDICT_LABELS: Record<Verdict, string> = {
  likely_causal: 'Likely causal',
  coincidental: 'Coincidental',
  insufficient_evidence: 'Insufficient evidence',
}

interface ConsideredChangesListProps {
  changes: ConsideredChangeView[]
  validEvidenceIds: ReadonlySet<string>
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
  className?: string
}

export function ConsideredChangesList({
  changes,
  validEvidenceIds,
  onSelectEvidence,
  className,
}: ConsideredChangesListProps) {
  return (
    <Tile title="Considered changes" className={className}>
      {changes.length === 0 ? (
        <StateNote>No changes were evaluated in this window.</StateNote>
      ) : (
        <ul className="flex flex-col divide-y divide-line">
          {changes.map((change, index) => (
            <li
              key={change.change_event_id ?? change.evidence_id ?? `change-${index}`}
              className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0"
            >
              <div className="flex flex-wrap items-center gap-2">
                {change.evidence_id ? (
                  <CitationChip
                    evidenceId={change.evidence_id}
                    validEvidenceIds={validEvidenceIds}
                    reference
                    onSelect={onSelectEvidence}
                  />
                ) : (
                  <span
                    translate={change.service ? 'no' : undefined}
                    className="text-sm text-ink-muted"
                  >
                    {change.service ?? 'Change'}
                  </span>
                )}
                <Badge variant="outline" className={VERDICT_STYLES[change.verdict]}>
                  {VERDICT_LABELS[change.verdict]}
                </Badge>
              </div>
              <MechanismText
                text={change.reason}
                reference
                validEvidenceIds={validEvidenceIds}
                onSelectEvidence={onSelectEvidence}
                className="max-w-prose text-[15px]"
              />
            </li>
          ))}
        </ul>
      )}
    </Tile>
  )
}
