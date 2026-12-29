import { useId, useRef } from 'react'
import { flushSync } from 'react-dom'
import { AlertTriangleIcon } from 'lucide-react'

import { ActionTile } from '@/components/incident/ActionTile'
import { ChallengeSection } from '@/components/incident/ChallengeSection'
import { ConsideredChangesList } from '@/components/incident/ConsideredChangesList'
import { EvidenceTile } from '@/components/incident/EvidenceTile'
import { GeminiCallLog } from '@/components/incident/GeminiCallLog'
import { GroundPicture } from '@/components/incident/GroundPicture'
import { HypothesisCard, HypothesisRow, WrittenBy } from '@/components/incident/HypothesisCard'
import { LazyServiceMap } from '@/components/incident/LazyServiceMap'
import { StormTile } from '@/components/incident/StormTile'
import { Part } from '@/components/incident/Part'
import { Proof } from '@/components/incident/Proof'
import { DiagnosisCodeReference } from './DiagnosisCodeReference'
import { SecondOpinionLine } from '@/components/incident/SecondOpinionLine'
import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { InvestigatingTile, RunEndedTile } from '@/components/incident/InvestigatingTile'
import { LoadFailed } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { canChallenge, readForm, writeForm, type ChallengeForm } from '@/lib/challenge'
import { useDraft } from '@/lib/drafts'
import { groundOf, isHealed } from '@/lib/ground'
import { EMPTY_RUN, type RunState } from '@/lib/investigationRun'
import { useActions, useTopology } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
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

const DEFAULT_DEGRADED_BANNER = 'Gemini unavailable. This run has no AI answer.'

interface DiagnosisTabProps {
  incident: IncidentSummary
  investigation: Investigation | null
  /** Why the investigation could not be loaded: there is one, and what it says is not known. */
  loadError?: Error | null
  onRetryLoad?: () => void
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
  onClearServiceFilter: () => void
  /** The item open in the drawer, so a hidden evidence row can open the table. */
  selectedEvidenceId?: string | null
  onSelectEvidence: (evidenceId: string, verification?: CitationVerification) => void
  onOpenCodeFix?: () => void
  onOpenActions: () => void
  /** The alerts of the incident, listed while a run is in progress. */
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

/** The answer first and largest, then what supports it, band by band. */
export function DiagnosisTab({
  incident,
  investigation,
  loadError = null,
  onRetryLoad = () => {},
  selectedService,
  onSelectService,
  onClearServiceFilter,
  selectedEvidenceId = null,
  onSelectEvidence,
  onOpenCodeFix,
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

  const validEvidenceIds = new Set<string>(investigation?.evidence_ids ?? [])
  const ranked = [...(investigation?.hypotheses ?? [])].sort((a, b) => a.rank - b.rank)
  const filtered = selectedService
    ? ranked.filter(
        (h) =>
          h.suspected_service === selectedService || h.corrected_service === selectedService,
      )
    : ranked

  // Only the overall rank 1 is the answer; everything else is a row.
  const lead = filtered[0] && filtered[0].id === ranked[0]?.id ? filtered[0] : null
  const others = lead ? filtered.slice(1) : filtered
  const ended =
    !firing &&
    investigation !== null &&
    ranked.length === 0 &&
    (investigation.status === 'failed' || investigation.status === 'degraded')

  // A re-run that ended without an answer keeps the earlier run's answer below it, read-only.
  const afterAnswerlessRerun = ended && keepsEarlierAnswer(investigation)
  const earlierLead =
    afterAnswerlessRerun && earlier && earlier.id !== investigation.id
      ? [...earlier.hypotheses].sort((a, b) => a.rank - b.rank)[0]
      : undefined
  const earlierShown = earlierLead && earlier ? earlier : null
  const earlierLabel = earlierShown ? earlierRunLabel(earlierShown.started_at) : null
  // Anything on the page that still comes from an earlier run says so (DESIGN.md, Failed re-run).
  const earlierRuns: EarlierRuns | null =
    afterAnswerlessRerun && investigation
      ? { latestId: investigation.id, earlier: earlierShown, runs }
      : null

  const citing = { incidentId: incident.id, validEvidenceIds, onSelectEvidence }
  const earlierCiting = {
    validEvidenceIds: new Set<string>(earlierShown?.evidence_ids ?? []),
    onSelectEvidence: onSelectEarlierEvidence ?? onSelectEvidence,
  }

  // The picture is of the latest answer, whatever the filter; after a run without one, of the earlier answer.
  const drawn = earlierLead ?? (firing ? undefined : ranked[0])
  const topology = useTopology(incident.id)
  const { data: actions } = useActions(incident.id)
  const ground = groundOf({
    services: incident.services,
    alerts,
    answer: drawn,
    edges: topology.data?.edges,
  })
  const healed = isHealed(ground.origin, actions, alerts)

  // What can be challenged: the answer on the page, which is the earlier run's after a run without one.
  const challenged = earlierShown ?? (firing || !investigation || !canChallenge(investigation) ? null : investigation)
  const challengedAnswer = (earlierShown ? earlierLead : ranked[0]) ?? null
  // The second opinion is about the answer on the page too, and is asked for finished runs only.
  const finished = !firing && ['done', 'degraded', 'failed'].includes(investigation?.status ?? '')
  const secondOpinionOf = earlierShown?.id ?? (finished ? (investigation?.id ?? null) : null)
  // Kept per run and answer: a new one starts with nothing picked, and another tab does not lose the pick.
  const [formText, setFormText] = useDraft(`challenge ${challenged?.id ?? ''} ${challengedAnswer?.id ?? ''}`)
  const form = readForm(formText)
  const challengeId = useId()
  const challengeButton = useRef<HTMLButtonElement>(null)
  const challengeHeading = useRef<HTMLHeadingElement>(null)
  const openChallenge = (pick?: Pick<ChallengeForm, 'service' | 'category'>) => {
    // Drawn at once, so that there is a heading to go to.
    flushSync(() => setFormText(writeForm({ ...form, ...pick, open: true })))
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    challengeHeading.current?.scrollIntoView({ behavior: reduced ? 'instant' : 'smooth', block: 'start' })
    challengeHeading.current?.focus({ preventScroll: true })
  }
  const closeChallenge = () => {
    flushSync(() => setFormText(writeForm({ ...form, open: false })))
    challengeButton.current?.focus()
  }

  return (
    <>
      {/* Filled once, when a watched run's result is on screen. The region is always there so it is announced. */}
      <p role="status" className="sr-only" data-testid="run-announcer">
        {reveal.announcement}
      </p>

      <Band tone="layer-3">
        <StreetColumn className="pt-15 pb-16 max-[901px]:pt-9 max-[901px]:pb-12">
          {isDegraded ? (
            <div
              role="alert"
              className="dark mb-9 flex items-center gap-2.5 rounded-chip bg-warning-tint px-4.5 py-3.5 text-base font-bold text-ink"
            >
              <AlertTriangleIcon className="size-5 shrink-0 text-warning" aria-hidden />
              <span>{degradedReason || DEFAULT_DEGRADED_BANNER}</span>
            </div>
          ) : null}
          <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,500px)] items-start gap-x-14 gap-y-10 max-[901px]:grid-cols-1">
            {/* The band is dark in both themes, so what is on it takes the night colours. */}
            <div className="vt-answer dark min-w-0 text-ink">
              {firing ? (
                <InvestigatingTile
                  run={run}
                  connectionState={connectionState}
                  pollingMs={pollingMs}
                  replacesAnswer={reveal.replacesAnswer}
                />
              ) : lead && investigation ? (
                <HypothesisCard
                  {...citing}
                  hypothesis={lead}
                  model={investigation.model}
                  total={ranked.length}
                  closing={reveal.justRevealed}
                />
              ) : ended && investigation ? (
                <div className="flex flex-col gap-10">
                  <RunEndedTile
                    outcome={investigation.status === 'failed' ? 'failed' : 'degraded'}
                    reason={
                      (investigation.status === 'failed' ? investigation.error : degradedReason) ||
                      run.reason
                    }
                    run={run.investigationId === investigation.id && run.current ? run : null}
                  />
                  {earlierLead && earlierShown ? (
                    <OpenEvidenceContext value={earlierOpenEvidence}>
                      <HypothesisCard
                        {...earlierCiting}
                        incidentId={incident.id}
                        hypothesis={earlierLead}
                        model={earlierShown.model}
                        total={earlierShown.hypotheses.length}
                        readOnly
                        label={`Earlier answer, hypothesis ${earlierLead.rank}`}
                        heading={
                          <p className="border-t-3 border-line-strong pt-6 text-[17px] font-bold text-ink">
                            {earlierLabel}
                          </p>
                        }
                      />
                    </OpenEvidenceContext>
                  ) : null}
                </div>
              ) : !investigation && loadError ? (
                <section aria-label="Diagnosis not loaded" className="flex flex-col items-start gap-4">
                  <h2 className="type-street-title">Couldn&apos;t load the diagnosis</h2>
                  <LoadFailed
                    error={loadError}
                    fallback="The request did not get an answer."
                    onRetry={onRetryLoad}
                    className="text-[20px]"
                  />
                </section>
              ) : (
                <section aria-label="No answer" className="flex flex-col items-start gap-4">
                  {!investigation ? (
                    <>
                      <h2 className="type-street-title">No investigation yet</h2>
                      <p className="max-w-[27em] text-[20px]">
                        Use Re-run investigation in the header to rank hypotheses with cited evidence.
                      </p>
                    </>
                  ) : selectedService ? (
                    <>
                      <p className="text-[20px]">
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
                      <Button type="button" variant="line" size="street" onClick={onClearServiceFilter}>
                        Show all hypotheses
                      </Button>
                    </>
                  ) : (
                    <p className="text-[20px]">No hypotheses generated yet.</p>
                  )}
                </section>
              )}
              {onOpenCodeFix && finished && lead && investigation && !earlierShown && !loadError &&
                investigation.status !== 'failed' && (
                  <DiagnosisCodeReference id={investigation.id} answer={lead} onOpen={onOpenCodeFix} />
                )}
              <SecondOpinionLine
                investigationId={secondOpinionOf}
                answer={challengedAnswer}
                controls={form.open ? challengeId : undefined}
                onCompare={(rival) => openChallenge({ service: rival.service ?? '', category: rival.category })}
              />
              {challenged ? (
                <div className="mt-9 flex flex-col items-start gap-3 border-t border-line-strong pt-6">
                  <p className="max-w-[60ch] text-base">
                    {challengedAnswer
                      ? 'Suspect something else? See which signs each suspect would leave, and which are missing.'
                      : 'Suspect something? See which signs it would leave, and which are missing.'}
                  </p>
                  <Button
                    ref={challengeButton}
                    type="button"
                    variant="line"
                    size="street"
                    aria-controls={form.open ? challengeId : undefined}
                    onClick={() => openChallenge()}
                  >
                    {challengedAnswer ? 'Challenge this answer' : 'Check a suspect'}
                  </Button>
                </div>
              ) : null}
            </div>

            <div className="vt-storm flex min-w-0 flex-col gap-4">
              {firing ? (
                <StormTile incident={incident} alerts={alerts ?? []} />
              ) : (
                <>
                  {topology.isLoading ? (
                    // The order of the layers is not known yet.
                    <div aria-hidden className="h-104 rounded-chip bg-layer-3b" />
                  ) : ground.layers.length > 0 ? (
                    <GroundPicture
                      ground={ground}
                      healed={healed}
                      suffix={earlierLabel && ground.origin ? ` ${earlierLabel}` : ''}
                    />
                  ) : null}
                  {earlierLabel && ground.origin ? <p className="text-base font-bold">{earlierLabel}</p> : null}
                  {healed ? (
                    <p className="max-w-[60ch] text-base">
                      The crack is closed: the fix on <b translate="no">{ground.origin}</b> ran and passed its checks.
                    </p>
                  ) : null}
                  <StormTile
                    incident={incident}
                    stillFiring={alerts?.some((alert) => alert.status === 'firing') ?? false}
                  />
                </>
              )}
            </div>
          </div>
        </StreetColumn>
      </Band>

      {challenged && form.open ? (
        <OpenEvidenceContext value={earlierShown ? earlierOpenEvidence : selectedEvidenceId}>
          <ChallengeSection
            id={challengeId}
            investigationId={challenged.id}
            answer={challengedAnswer}
            form={form}
            onChange={(next) => setFormText(writeForm(next))}
            onClose={closeChallenge}
            onSelectEvidence={earlierShown ? earlierCiting.onSelectEvidence : onSelectEvidence}
            fromRun={earlierLabel}
            headingRef={challengeHeading}
          />
        </OpenEvidenceContext>
      ) : null}

      {!firing && lead ? <Proof key={lead.id} {...citing} hypothesis={lead} /> : null}
      {!firing && earlierLead ? (
        <OpenEvidenceContext value={earlierOpenEvidence}>
          <Proof {...earlierCiting} hypothesis={earlierLead} fromRun={earlierLabel} />
        </OpenEvidenceContext>
      ) : null}

      {firing ? null : (
        <div className="street-halves">
          {earlierShown ? (
            <OpenEvidenceContext value={earlierOpenEvidence}>
              <UncertaintyPanel {...earlierCiting} investigation={earlierShown} fromRun={earlierLabel} />
            </OpenEvidenceContext>
          ) : investigation && !ended ? (
            <UncertaintyPanel
              investigation={investigation}
              validEvidenceIds={validEvidenceIds}
              onSelectEvidence={onSelectEvidence}
            />
          ) : null}
          <ActionTile incidentId={incident.id} onOpenActions={onOpenActions} earlierRuns={earlierRuns} />
        </div>
      )}

      {investigation && !firing ? (
        <EvidenceTile
          investigationId={investigation.id}
          answer={ranked[0]}
          selectedService={selectedService}
          selectedEvidenceId={selectedEvidenceId}
          onSelectEvidence={onSelectEvidence}
        />
      ) : null}

      {/* Drawn during a run too, so the map keeps its place in the page and the focus on it. */}
      <Band tone="paper" className="flex-1">
        <StreetColumn className="pb-18 max-[901px]:pb-12">
          <h2 className={cn('type-street-heading mb-7', (firing || !investigation) && 'pt-14')}>More detail</h2>
          <div className="grid grid-cols-2 items-start gap-x-12.5 gap-y-11 max-[901px]:grid-cols-1">
            {!firing && others.length > 0 && investigation ? (
              <Part title="Other possible causes">
                <ul className="flex flex-col divide-y divide-rule">
                  {others.map((hypothesis) => (
                    <HypothesisRow
                      {...citing}
                      key={hypothesis.id}
                      hypothesis={hypothesis}
                      model={investigation.model}
                    />
                  ))}
                </ul>
              </Part>
            ) : null}
            <LazyServiceMap
              incidentId={incident.id}
              selectedService={selectedService}
              onSelectService={onSelectService}
              answer={firing ? undefined : ranked[0]}
              // After a re-run without an answer the topology's origin is not this run's: the earlier answer's
              // is drawn instead, labelled, or none. Nor has a rejected or unsupported answer an origin, as in the
              // picture above.
              withholdOrigin={
                firing || (afterAnswerlessRerun && !earlierLead) || (drawn !== undefined && !ground.origin)
              }
              earlier={earlierLead && earlierLabel ? { answer: earlierLead, label: earlierLabel } : null}
              evidenceOf={challenged?.id}
            />

            {investigation && !firing ? (
              <>
                <ConsideredChangesList
                  changes={investigation.considered_changes}
                  validEvidenceIds={validEvidenceIds}
                  onSelectEvidence={onSelectEvidence}
                />
                <Part title="Investigation summary" meta={<WrittenBy model={investigation.model} />}>
                  {ranked[0]?.status === 'human_corrected' ? (
                    <p className="mb-1.5 text-[14px] font-bold text-ink-muted">
                      Model's original summary, written before the correction
                    </p>
                  ) : null}
                  <p className="max-w-prose text-base wrap-anywhere text-ink">
                    {investigation.summary ? aiTimes(investigation.summary) : 'Not reported by backend'}
                  </p>
                  <p className="mt-3 text-base text-ink-muted">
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
                </Part>
                <GeminiCallLog
                  investigationId={investigation.id}
                  fallbackCalls={investigation.llm_calls}
                  hallucinatedDropped={investigation.hallucinated_dropped}
                  className="col-span-full"
                />
              </>
            ) : null}
          </div>
        </StreetColumn>
      </Band>
    </>
  )
}
