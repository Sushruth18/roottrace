import { AlertTriangleIcon, HistoryIcon, XIcon } from 'lucide-react'

import { ConsideredChangesList } from '@/components/incident/ConsideredChangesList'
import { GeminiCallLog } from '@/components/incident/GeminiCallLog'
import { HypothesisCard } from '@/components/incident/HypothesisCard'
import { ReviewBar } from '@/components/incident/ReviewBar'
import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import type {
  CitationVerification,
  IncidentSummary,
  Investigation,
  Service,
} from '@/types/api'

const DEFAULT_DEGRADED_BANNER = 'Gemini unavailable — ranking below is rule-based only.'

function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return 'unknown time'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

interface DiagnosisTabProps {
  incident: IncidentSummary
  investigation: Investigation | null
  selectedService: Service | null
  onClearServiceFilter: () => void
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
}

export function DiagnosisTab({
  incident,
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

  const isDegraded = investigation.status === 'degraded' || investigation.degraded
  const degradedReason =
    typeof investigation.degraded_reason === 'string'
      ? investigation.degraded_reason.trim()
      : ''
  const degradedMessage = degradedReason || DEFAULT_DEGRADED_BANNER
  const isReplay = investigation.mode === 'bundle'
  const replayTime = formatUtcTimestamp(investigation.started_at ?? incident.window_start)
  const validEvidenceIds = new Set<string>(investigation.evidence_ids)
  const rankedHypotheses = [...investigation.hypotheses].sort((a, b) => a.rank - b.rank)

  const filteredHypotheses = selectedService
    ? rankedHypotheses.filter(
        (h) =>
          h.suspected_service === selectedService ||
          h.corrected_service === selectedService,
      )
    : rankedHypotheses

  return (
    <div className="grid gap-4">
      {isDegraded ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-lg border border-warning/50 bg-warning/10 px-4 py-4 text-sm font-medium text-warning"
        >
          <AlertTriangleIcon className="size-4 shrink-0" aria-hidden />
          <span>{degradedMessage}</span>
        </div>
      ) : null}

      {isReplay ? (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-primary/40 bg-primary/10 px-4 py-2 text-xs font-medium text-primary"
        >
          <HistoryIcon className="size-4 shrink-0" aria-hidden />
          <span>Replay of telemetry captured at {replayTime}</span>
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
                {investigation.model ?? '—'}
              </Badge>
              <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                status: {investigation.status}
              </Badge>
            </div>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <p className="text-sm leading-relaxed text-foreground">
            {investigation.summary ?? 'Not reported by backend'}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">Symptom services (downstream):</span>
            {investigation.symptom_services.length === 0 ? (
              <span className="text-xs text-muted-foreground">—</span>
            ) : (
              investigation.symptom_services.map((svc) => (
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
                {selectedService ? (
                  <>
                    No hypotheses target{' '}
                    <span className="font-mono text-foreground">{selectedService}</span>.
                  </>
                ) : (
                  'No hypotheses generated yet.'
                )}
              </span>
              {selectedService ? (
                <Button type="button" variant="outline" size="sm" onClick={onClearServiceFilter}>
                  Show all hypotheses
                </Button>
              ) : null}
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
        changes={investigation.considered_changes}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
      />

      <ReviewBar incidentId={incident.id} hypotheses={rankedHypotheses} />

      <GeminiCallLog
        investigationId={investigation.id}
        fallbackCalls={investigation.llm_calls}
        hallucinatedDropped={investigation.hallucinated_dropped}
      />
    </div>
  )
}
