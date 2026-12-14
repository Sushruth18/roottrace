import { CitationChip, MechanismText } from '@/components/incident/CitationChip'
import { Section } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import type { CitationVerification, ConsideredChangeView, Verdict } from '@/types/api'

const VERDICT_STYLES: Record<Verdict, string> = {
  likely_causal: 'border-critical text-critical',
  coincidental: 'border-rule text-muted-foreground',
  insufficient_evidence: 'border-warning text-warning',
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
}

export function ConsideredChangesList({
  changes,
  validEvidenceIds,
  onSelectEvidence,
}: ConsideredChangesListProps) {
  return (
    <Section title="Considered changes">
      {changes.length === 0 ? (
        <p className="text-sm text-muted-foreground">No changes were evaluated in this window.</p>
      ) : (
        <ul className="flex flex-col divide-y">
          {changes.map((change, index) => (
            <li
              key={change.change_event_id ?? change.evidence_id ?? `change-${index}`}
              className="flex flex-col gap-2 py-4 first:pt-0"
            >
              <div className="flex flex-wrap items-center gap-2">
                {change.evidence_id ? (
                  <CitationChip
                    evidenceId={change.evidence_id}
                    validEvidenceIds={validEvidenceIds}
                    verification="verified"
                    onSelect={onSelectEvidence}
                  />
                ) : (
                  <span
                    translate={change.service ? 'no' : undefined}
                    className="text-sm text-muted-foreground"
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
                validEvidenceIds={validEvidenceIds}
                onSelectEvidence={onSelectEvidence}
                className="max-w-prose"
              />
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}
