import { AlertTriangleIcon } from 'lucide-react'

import { ActionTile } from '@/components/incident/ActionTile'
import { ConsideredChangesList } from '@/components/incident/ConsideredChangesList'
import { EvidenceTile } from '@/components/incident/EvidenceTile'
import { GeminiCallLog } from '@/components/incident/GeminiCallLog'
import { HypothesisCard, HypothesisRow, WrittenBy } from '@/components/incident/HypothesisCard'
import { LazyServiceMap } from '@/components/incident/LazyServiceMap'
import { StormTile } from '@/components/incident/StormTile'
import { Tile } from '@/components/incident/Tile'
import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { InvestigatingTile, RunEndedTile } from '@/components/incident/InvestigatingTile'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { EMPTY_RUN, type RunState } from '@/lib/investigationRun'
import { humanize } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import { useAnswerReveal } from '@/lib/useAnswerReveal'
import type { StreamConnectionState } from '@/lib/useIncidentStream'
import { earlierRunLabel, keepsEarlierAnswer, type EarlierRuns } from '@/lib/earlierAnswer'
import { OpenEvidenceContext, type SelectEvidence } from '@/lib/openEvidence'
import { cn } from '@/lib/utils'
import type {
  Alert,
  CitationVerification,
  IncidentSummary,
  Investigation,
  InvestigationSummary,
  Service,
} from '@/types/api'

const DEFAULT_DEGRADED_BANNER = 'Gemini unavailable — ranking below is rule-based only.'

/** Below 1100px every tile takes the one column, in DOM order. */
const STACK = 'max-[1100px]:col-[1/-1] max-[1100px]:row-auto'
/** While a run is in progress: the storm across the top, the Investigating tile beside the map. */
const FIRING = {
  answer: cn('vt-answer col-[1/8] row-[2/4] min-w-0', STACK),
  storm: cn('vt-storm col-[1/13] row-[1]', STACK),
  map: cn('vt-map col-[8/13] row-[2/4]', STACK),
}

const SLOT = {
  // The vt-* classes name these tiles for the storm-to-answer view transition (index.css).
  answer: cn('vt-answer col-[1/8] row-[1/4] min-w-0', STACK),
  storm: cn('vt-storm col-[8/13] row-[1]', STACK),
  map: cn('vt-map col-[8/13] row-[2]', STACK),
  // Hugs its content: the floor shows below the right column.
  others: cn('vt-others col-[8/13] row-[3] self-start', STACK),
  evidence: cn('col-[1/9] row-[4]', STACK),
  // Hugs its content too, so it does not stretch beside a long evidence table.
  action: cn('col-[9/13] row-[4] self-start', STACK),
  // With no investigation there is no evidence tile to sit beside.
  actionAlone: cn('col-[1/13] row-[4]', STACK),
  changes: cn('col-[1/9] row-[5]', STACK),
  summary: cn('col-[9/13] row-[5]', STACK),
  calls: cn('col-[1/13] row-[6]', STACK),
}

interface DiagnosisTabProps {
  incident: IncidentSummary
  investigation: Investigation | null
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
  onClearServiceFilter: () => void
  /** The item open in the drawer, so a hidden evidence row can open the table. */
  selectedEvidenceId?: string | null
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
  onOpenActions: () => void
  /** The alerts of the incident, listed in the storm tile while a run is in progress. */
  alerts?: Alert[]
  /** What the backend has reported about the run being watched. */
  run?: RunState
  connectionState?: StreamConnectionState
  /** Set while the event stream is down and the page polls instead: the interval in ms. */
  pollingMs?: number
  /**
   * The newest earlier run, fetched when the latest one ended without an answer. Its answer is shown
   * read-only below the failure.
   */
  earlier?: Investigation | null
  /** Opens the drawer on the earlier run's evidence. */
  onSelectEarlierEvidence?: SelectEvidence
  /** The item open in the drawer when it shows the earlier run's evidence. */
  earlierOpenEvidence?: string | null
  /** The incident's runs, newest first, once loaded: dates an action from an older run. */
  runs?: readonly InvestigationSummary[]
}

/** The incident board: the answer first and largest, what supports it around it. */
export function DiagnosisTab({
  incident,
  investigation,
  selectedService,
  onSelectService,
  onClearServiceFilter,
  selectedEvidenceId = null,
  onSelectEvidence,
  onOpenActions,
  alerts,
  run = EMPTY_RUN,
  connectionState = 'idle',
  pollingMs = 0,
  earlier = null,
  onSelectEarlierEvidence,
  earlierOpenEvidence = null,
  runs,
}: DiagnosisTabProps) {
  const aiTimes = useAiTimes()
  const reveal = useAnswerReveal(investigation, run)
  const { firing } = reveal
  const isDegraded =
    !firing &&
    investigation !== null &&
    (investigation.status === 'degraded' || investigation.degraded)
  const degradedReason =
    typeof investigation?.degraded_reason === 'string' ? investigation.degraded_reason.trim() : ''
  const isReplay = !firing && investigation?.mode === 'bundle'

  const validEvidenceIds = new Set<string>(investigation?.evidence_ids ?? [])
  const ranked = [...(investigation?.hypotheses ?? [])].sort((a, b) => a.rank - b.rank)
  const filtered = selectedService
    ? ranked.filter(
        (h) =>
          h.suspected_service === selectedService || h.corrected_service === selectedService,
      )
    : ranked

  // Only the overall rank 1 takes the answer tile; everything else is a row.
  const lead = filtered[0] && filtered[0].id === ranked[0]?.id ? filtered[0] : null
  const others = lead ? filtered.slice(1) : filtered
  const ended =
    !firing &&
    investigation !== null &&
    ranked.length === 0 &&
    (investigation.status === 'failed' || investigation.status === 'degraded')
  const slot = firing ? FIRING : SLOT

  // A re-run that ended without an answer keeps the earlier run's answer below it, read-only.
  const afterAnswerlessRerun = ended && keepsEarlierAnswer(investigation)
  const earlierLead =
    afterAnswerlessRerun && earlier && earlier.id !== investigation.id
      ? [...earlier.hypotheses].sort((a, b) => a.rank - b.rank)[0]
      : undefined
  const earlierShown = earlierLead && earlier ? earlier : null
  const earlierLabel = earlierShown ? earlierRunLabel(earlierShown.started_at) : null
  // Anything on the board that still comes from an earlier run says so (DESIGN.md, Failed re-run).
  const earlierRuns: EarlierRuns | null =
    afterAnswerlessRerun && investigation
      ? { latestId: investigation.id, earlier: earlierShown, runs }
      : null

  const unknowns = investigation && !firing ? (
    <UncertaintyPanel
      investigation={investigation}
      validEvidenceIds={validEvidenceIds}
      onSelectEvidence={onSelectEvidence}
    />
  ) : null

  const citing = { incidentId: incident.id, validEvidenceIds, onSelectEvidence }

  return (
    <div className="flex flex-col gap-4">
      {/* Filled once, when a watched run's result is on screen. The region is always there so it is announced. */}
      <p role="status" className="sr-only" data-testid="run-announcer">
        {reveal.announcement}
      </p>
      {isDegraded ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-control bg-warning-tint px-4 py-3 text-sm font-bold text-ink"
        >
          <AlertTriangleIcon className="size-4 shrink-0 text-warning" aria-hidden />
          <span>{degradedReason || DEFAULT_DEGRADED_BANNER}</span>
        </div>
      ) : null}
      {isReplay ? (
        <p role="status" className="text-sm text-ink-muted">
          Replay of telemetry captured at{' '}
          {formatIstDateTime(
            investigation.started_at ?? incident.window_start,
            'unknown time',
          )}
          .
        </p>
      ) : null}

      <div className="grid grid-cols-12 grid-rows-[auto_auto_1fr] gap-4 max-[1100px]:grid-cols-1 max-[1100px]:grid-rows-none">
        <div className={slot.answer}>
          {firing ? (
            <InvestigatingTile
              run={run}
              connectionState={connectionState}
              pollingMs={pollingMs}
              replacesAnswer={reveal.replacesAnswer}
            />
          ) : lead && investigation ? (
            <HypothesisCard {...citing} hypothesis={lead} model={investigation.model} total={ranked.length}>
              {unknowns}
            </HypothesisCard>
          ) : ended && investigation ? (
            <div className="flex h-full flex-col gap-4">
              <RunEndedTile
                outcome={investigation.status === 'failed' ? 'failed' : 'degraded'}
                reason={
                  (investigation.status === 'failed' ? investigation.error : degradedReason) ||
                  run.reason
                }
                run={run.investigationId === investigation.id && run.current ? run : null}
                className={earlierLead ? 'h-auto' : undefined}
              />
              {earlierLead && earlier ? (
                <OpenEvidenceContext value={earlierOpenEvidence}>
                  <HypothesisCard
                    incidentId={incident.id}
                    hypothesis={earlierLead}
                    model={earlier.model}
                    total={earlier.hypotheses.length}
                    validEvidenceIds={new Set<string>(earlier.evidence_ids)}
                    onSelectEvidence={onSelectEarlierEvidence ?? onSelectEvidence}
                    readOnly
                    label={`Earlier answer, hypothesis ${earlierLead.rank}`}
                    heading={
                      <p className="text-[15px] font-bold text-ink">
                        {earlierLabel}
                      </p>
                    }
                  >
                    <UncertaintyPanel
                      investigation={earlier}
                      validEvidenceIds={new Set<string>(earlier.evidence_ids)}
                      onSelectEvidence={onSelectEarlierEvidence ?? onSelectEvidence}
                    />
                  </HypothesisCard>
                </OpenEvidenceContext>
              ) : null}
            </div>
          ) : (
            <section
              aria-label="No answer"
              className="flex h-full flex-col gap-4 rounded-tile border border-line bg-tile p-8"
            >
              {!investigation ? (
                <>
                  <h2 className="text-[15px] font-bold text-ink">No investigation yet</h2>
                  <p className="text-sm text-ink-muted">
                    Use Re-run investigation in the header to rank hypotheses with cited evidence.
                  </p>
                </>
              ) : selectedService ? (
                <>
                  <p className="text-[15px] text-ink">
                    {filtered.length === 0 ? (
                      <>
                        No hypotheses point at <b>{selectedService}</b>.
                      </>
                    ) : (
                      <>
                        The rank 1 answer is not about <b>{selectedService}</b>.
                      </>
                    )}
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    className="self-start"
                    onClick={onClearServiceFilter}
                  >
                    Show all hypotheses
                  </Button>
                </>
              ) : (
                <p className="text-[15px] text-ink-muted">No hypotheses generated yet.</p>
              )}
              {unknowns}
            </section>
          )}
        </div>

        <StormTile
          incident={incident}
          alerts={firing ? alerts : undefined}
          stillFiring={alerts?.some((alert) => alert.status === 'firing') ?? false}
          className={slot.storm}
        />
        <LazyServiceMap
          incidentId={incident.id}
          selectedService={selectedService}
          onSelectService={onSelectService}
          answer={firing ? undefined : ranked[0]}
          // After a re-run without an answer the topology's origin is not this run's: the earlier answer's
          // is drawn instead, labelled, or none.
          withholdOrigin={firing || (afterAnswerlessRerun && !earlierLead)}
          earlier={earlierLead && earlierLabel ? { answer: earlierLead, label: earlierLabel } : null}
          className={slot.map}
        />

        {!firing && others.length > 0 && investigation ? (
          <Tile title="Other hypotheses" className={SLOT.others}>
            <ul className="flex flex-col divide-y divide-line">
              {others.map((hypothesis) => (
                <HypothesisRow
                  {...citing}
                  key={hypothesis.id}
                  hypothesis={hypothesis}
                  model={investigation.model}
                />
              ))}
            </ul>
          </Tile>
        ) : null}

        {investigation && !firing ? (
          <EvidenceTile
            investigationId={investigation.id}
            answer={ranked[0]}
            selectedService={selectedService}
            selectedEvidenceId={selectedEvidenceId}
            onSelectEvidence={onSelectEvidence}
            className={SLOT.evidence}
          />
        ) : null}
        {firing ? null : (
          <ActionTile
            incidentId={incident.id}
            onOpenActions={onOpenActions}
            earlierRuns={earlierRuns}
            className={investigation ? SLOT.action : SLOT.actionAlone}
          />
        )}

        {investigation && !firing ? (
          <>
            <ConsideredChangesList
              changes={investigation.considered_changes}
              validEvidenceIds={validEvidenceIds}
              onSelectEvidence={onSelectEvidence}
              className={SLOT.changes}
            />
            <Tile
              title="Investigation summary"
              meta={<WrittenBy model={investigation.model} />}
              className={SLOT.summary}
            >
              {ranked[0]?.status === 'human_corrected' ? (
                <p className="mb-1.5 text-[13px] font-bold text-ink-muted">
                  Model's original summary, written before the correction
                </p>
              ) : null}
              <p className="max-w-prose text-[15px] leading-relaxed wrap-anywhere text-ink">
                {investigation.summary ? aiTimes(investigation.summary) : 'Not reported by backend'}
              </p>
              <p className="mt-3 text-sm text-ink-muted">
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
            </Tile>
            <GeminiCallLog
              investigationId={investigation.id}
              fallbackCalls={investigation.llm_calls}
              hallucinatedDropped={investigation.hallucinated_dropped}
              className={SLOT.calls}
            />
          </>
        ) : null}
      </div>
    </div>
  )
}
