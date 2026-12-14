import { AlertTriangleIcon } from 'lucide-react'

import { ConsideredChangesList } from '@/components/incident/ConsideredChangesList'
import { GeminiCallLog } from '@/components/incident/GeminiCallLog'
import { HypothesisCard, HypothesisRow, WrittenBy } from '@/components/incident/HypothesisCard'
import { ReviewBar } from '@/components/incident/ReviewBar'
import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { Section } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { formatUtcTimestamp, humanize } from '@/lib/statusStyles'
import type {
  CitationVerification,
  IncidentSummary,
  Investigation,
  Service,
} from '@/types/api'

const DEFAULT_DEGRADED_BANNER = 'Gemini unavailable — ranking below is rule-based only.'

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
      <Section
        title="No investigation yet"
        description="Use Re-run investigation in the header to rank hypotheses with cited evidence."
      />
    )
  }

  const isDegraded = investigation.status === 'degraded' || investigation.degraded
  const degradedReason =
    typeof investigation.degraded_reason === 'string'
      ? investigation.degraded_reason.trim()
      : ''
  const degradedMessage = degradedReason || DEFAULT_DEGRADED_BANNER
  const isReplay = investigation.mode === 'bundle'
  const replayTime = formatUtcTimestamp(
    investigation.started_at ?? incident.window_start,
    'unknown time',
  )
  const validEvidenceIds = new Set<string>(investigation.evidence_ids)
  const rankedHypotheses = [...investigation.hypotheses].sort((a, b) => a.rank - b.rank)

  const filteredHypotheses = selectedService
    ? rankedHypotheses.filter(
        (h) =>
          h.suspected_service === selectedService ||
          h.corrected_service === selectedService,
      )
    : rankedHypotheses

  // The overall rank-1 hypothesis is shown large; everything else is a compact row.
  const lead =
    filteredHypotheses[0] && filteredHypotheses[0].id === rankedHypotheses[0]?.id
      ? filteredHypotheses[0]
      : null
  const others = lead ? filteredHypotheses.slice(1) : filteredHypotheses

  return (
    <div className="flex flex-col gap-8">
      {isDegraded || isReplay || selectedService ? (
        <div className="flex flex-col gap-2">
          {isDegraded ? (
            <div
              role="alert"
              className="flex items-center gap-2 border border-warning bg-warning/10 px-4 py-3 text-sm font-bold text-foreground"
            >
              <AlertTriangleIcon className="size-4 shrink-0 text-warning" aria-hidden />
              <span>{degradedMessage}</span>
            </div>
          ) : null}

          {isReplay ? (
            <p role="status" className="text-sm text-muted-foreground">
              Replay of telemetry captured at {replayTime}.
            </p>
          ) : null}

          {selectedService ? (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-foreground">
                Showing hypotheses for <span className="font-bold">{selectedService}</span>.
              </span>
              <Button type="button" variant="ghost" size="xs" onClick={onClearServiceFilter}>
                Show all services
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      <Section
        title="Investigation summary"
        actions={<WrittenBy model={investigation.model} />}
      >
        <p className="max-w-prose text-base leading-relaxed text-foreground">
          {investigation.summary ?? 'Not reported by backend'}
        </p>
        <p className="text-sm text-muted-foreground">
          {investigation.symptom_services.length === 0 ? (
            'No downstream symptom services reported.'
          ) : (
            <>
              Symptoms seen downstream in{' '}
              <span translate="no">{investigation.symptom_services.join(', ')}</span>.
            </>
          )}{' '}
          Investigation status: {humanize(investigation.status)}.
        </p>
      </Section>

      <section aria-label="Hypotheses" className="flex flex-col gap-6">
        {filteredHypotheses.length === 0 ? (
          <div className="flex flex-wrap items-center gap-4 text-sm text-muted-foreground">
            <span>
              {selectedService ? (
                <>
                  No hypotheses point at{' '}
                  <span className="font-bold text-foreground">{selectedService}</span>.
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
          </div>
        ) : null}

        {lead ? (
          <HypothesisCard
            hypothesis={lead}
            model={investigation.model}
            validEvidenceIds={validEvidenceIds}
            onSelectEvidence={onSelectEvidence}
          />
        ) : null}

        {others.length > 0 ? (
          <div className="flex flex-col gap-2">
            <h3 className="text-sm text-muted-foreground">
              {lead ? 'Other hypotheses' : 'Hypotheses'}
            </h3>
            <ul className="flex flex-col divide-y border-y">
              {others.map((hypothesis) => (
                <HypothesisRow
                  key={hypothesis.id}
                  hypothesis={hypothesis}
                  model={investigation.model}
                  validEvidenceIds={validEvidenceIds}
                  onSelectEvidence={onSelectEvidence}
                />
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <UncertaintyPanel
        investigation={investigation}
        activeHypothesis={rankedHypotheses[0]}
        validEvidenceIds={validEvidenceIds}
        onSelectEvidence={onSelectEvidence}
      />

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
