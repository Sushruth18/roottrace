import { CitationChip } from '@/components/incident/CitationChip'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import type { CitationVerification, ConsideredChangeView, Verdict } from '@/types/api'

const VERDICT_STYLES: Record<Verdict, string> = {
  likely_causal: 'border-critical/50 bg-critical/10 text-critical',
  coincidental: 'border-border bg-muted text-muted-foreground',
  insufficient_evidence: 'border-warning/50 bg-warning/10 text-warning',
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
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <CardTitle className="text-sm font-medium">Considered changes</CardTitle>
        <CardDescription>
          Recent rollouts and config changes evaluated against incident telemetry.
        </CardDescription>
      </CardHeader>

      <CardContent>
        {changes.length === 0 ? (
          <p className="text-sm text-muted-foreground">No changes evaluated in this window.</p>
        ) : (
          <ul className="flex flex-col gap-4">
            {changes.map((change, index) => (
              <li
                key={change.change_event_id ?? change.evidence_id ?? `change-${index}`}
                className="flex flex-col gap-2 rounded-lg border bg-background p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  {change.evidence_id ? (
                    <CitationChip
                      evidenceId={change.evidence_id}
                      validEvidenceIds={validEvidenceIds}
                      verification="verified"
                      onSelect={onSelectEvidence}
                    />
                  ) : (
                    <span className="font-mono text-xs text-muted-foreground">
                      {change.service ?? 'change'}
                    </span>
                  )}
                  <Badge variant="outline" className={cn(VERDICT_STYLES[change.verdict])}>
                    {VERDICT_LABELS[change.verdict]}
                  </Badge>
                </div>
                <p className="text-sm text-foreground">{change.reason}</p>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
