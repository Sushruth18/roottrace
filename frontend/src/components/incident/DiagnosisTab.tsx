import { AlertTriangleIcon, XIcon } from 'lucide-react'

import { ConsideredChangesList } from '@/components/incident/ConsideredChangesList'
import { HypothesisCard } from '@/components/incident/HypothesisCard'
import { ReviewBar } from '@/components/incident/ReviewBar'
import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { PlaceholderPanel } from '@/components/layout/PlaceholderPanel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import type { CitationVerification, Investigation, Service } from '@/types/api'

interface DiagnosisTabProps {
  incidentId: string
  investigation: Investigation | null
  selectedService: Service | null
  onClearServiceFilter: () => void
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function DiagnosisTab({
  incidentId,
  investigation,
  selectedService,
  onClearServiceFilter,
  onSelectEvidence,
}: DiagnosisTabProps) {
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

  const filteredHypotheses = selectedService
    ? rankedHypotheses.filter(
        (h) =>
          h.suspected_service === selectedService ||
          h.corrected_service === selectedService,
      )
    : rankedHypotheses

  const consideredChanges = investigation.result.considered_changes ?? []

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

      {selectedService ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary/40 bg-primary/10 px-4 py-2 text-xs">
          <span className="font-mono text-primary">Filtered by: {selectedService}</span>
          <Button type="button" variant="ghost" size="xs" onClick={onClearServiceFilter}>
            <XIcon className="size-3" />
            Clear
          </Button>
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
        {filteredHypotheses.length === 0 ? (
          <Card>
            <CardContent className="flex items-center justify-between gap-4 py-6 text-sm text-muted-foreground">
              <span>
                No hypotheses target <span className="font-mono text-foreground">{selectedService}</span>.
              </span>
              <Button type="button" variant="outline" size="sm" onClick={onClearServiceFilter}>
                Show all hypotheses
              </Button>
            </CardContent>
          </Card>
        ) : (
          filteredHypotheses.map((hypothesis) => (
            <HypothesisCard
              key={hypothesis.id}
              hypothesis={hypothesis}
              model={investigation.model}
              validEvidenceIds={validEvidenceIds}
              onSelectEvidence={onSelectEvidence}
            />
          ))
        )}
      </div>

      <UncertaintyPanel investigation={investigation} activeHypothesis={rankedHypotheses[0]} />

      <ConsideredChangesList
        changes={consideredChanges}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
      />

      <ReviewBar incidentId={incidentId} hypotheses={rankedHypotheses} />

      <PlaceholderPanel title="Gemini call log" note="GeminiCallLog" />
    </div>
  )
}
