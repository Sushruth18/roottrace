import { AlertTriangleIcon } from 'lucide-react'

import { HypothesisCard } from '@/components/incident/HypothesisCard'
import { PlaceholderPanel } from '@/components/layout/PlaceholderPanel'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import type { CitationVerification, Investigation } from '@/types/api'

interface DiagnosisTabProps {
  investigation: Investigation | null
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function DiagnosisTab({ investigation, onSelectEvidence }: DiagnosisTabProps) {
  if (!investigation) {
    return (
      <div className="grid gap-4">
        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">No investigation yet</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground">
              This incident does not have a completed investigation yet. Click &ldquo;Re-run
              investigation&rdquo; in the header to generate hypotheses and citations.
            </p>
          </CardContent>
        </Card>
      </div>
    )
  }

  const isDegraded = investigation.degraded || investigation.status === 'degraded'
  const validEvidenceIds = new Set<string>(investigation.evidence_ids)
  const rankedHypotheses = [...investigation.hypotheses].sort((a, b) => a.rank - b.rank)

  return (
    <div className="grid gap-4">
      {isDegraded ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-lg border border-warning/50 bg-warning/10 px-4 py-4 text-sm font-medium text-warning"
        >
          <AlertTriangleIcon className="size-4 shrink-0" aria-hidden />
          <span>Gemini unavailable — ranking below is rule-based only.</span>
        </div>
      ) : null}

      <Card>
        <CardHeader className="gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-sm font-medium">Investigation summary</CardTitle>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline" className="border-ai/50 font-mono text-xs text-ai">
                {investigation.model}
              </Badge>
              <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                status: {investigation.status}
              </Badge>
            </div>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <p className="text-sm leading-relaxed text-foreground">{investigation.result.summary}</p>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">Symptom services (downstream):</span>
            {investigation.result.symptom_services.length === 0 ? (
              <span className="text-xs text-muted-foreground">None</span>
            ) : (
              investigation.result.symptom_services.map((svc) => (
                <Badge
                  key={svc}
                  variant="outline"
                  className="bg-muted font-mono text-xs text-muted-foreground"
                >
                  {svc}
                </Badge>
              ))
            )}
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-4">
        {rankedHypotheses.map((hypothesis) => (
          <HypothesisCard
            key={hypothesis.id}
            hypothesis={hypothesis}
            model={investigation.model}
            validEvidenceIds={validEvidenceIds}
            onSelectEvidence={onSelectEvidence}
          />
        ))}
      </div>

      <PlaceholderPanel title="What we don't know" note="UncertaintyPanel (always visible)" />
      <PlaceholderPanel title="Considered changes" note="ConsideredChangesList" />
      <PlaceholderPanel title="Review" note="ReviewBar" />
      <PlaceholderPanel title="Gemini call log" note="GeminiCallLog" />
    </div>
  )
}
