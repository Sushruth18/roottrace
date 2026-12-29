import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import type { UseQueryResult } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { ChallengeTab } from '@/components/incident/ChallengeTab'
import { CodeFixTab } from '@/components/incident/CodeFixTab'
import { EvidenceDrawer } from '@/components/evidence/EvidenceDrawer'
import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import { IncidentHeader } from '@/components/incident/IncidentHeader'
import { KnowledgeRules } from '@/components/incident/KnowledgeRules'
import { SignalsTab } from '@/components/incident/SignalsTab'
import { TimelineTab } from '@/components/incident/TimelineTab'
import { RefreshFailed, RetryButton } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { pageTitle } from '@/lib/pageTitle'
import { AiTextAnchor } from '@/lib/aiTextTimes'
import { actionBand, actionsInOrder, fixVerifiedAt } from '@/lib/actionSteps'
import { ApiError } from '@/lib/apiError'
import { createDrafts, DraftsContext } from '@/lib/drafts'
import { observeInvestigation, reduceRun, runIsActive } from '@/lib/investigationRun'
import { earlierRunId, keepsEarlierAnswer, type EarlierRuns } from '@/lib/earlierAnswer'
import {
  POLL_MS,
  useActions,
  useEvidenceList,
  useIncident,
  useInvestigation,
  useInvestigations,
} from '@/lib/queries'
import { readEvidenceParam, withEvidenceParam } from '@/lib/evidenceParam'
import { OpenEvidenceContext, returnFocus, type SelectEvidence } from '@/lib/openEvidence'
import { useFreshFixes } from '@/lib/useFreshFixes'
import { useIncidentStream } from '@/lib/useIncidentStream'
import { useSignalsView } from '@/lib/useSignalsView'
import { cn } from '@/lib/utils'
import type { Service } from '@/types/api'
import type { BandTone } from '@/lib/pageBand'
import { WORKSPACE_TABS, type WorkspaceTab } from '@/types/domain'

const DEFAULT_TAB: WorkspaceTab = 'diagnosis'

const TAB_LABELS: Record<WorkspaceTab, string> = {
  diagnosis: 'Diagnosis',
  signals: 'Signals',
  timeline: 'Timeline',
  actions: 'Actions',
  challenge: 'Challenge',
  'code-fix': 'Code Fix',
}

/** The column of the tabs that are one band. */
const TAB_COLUMN = 'pt-13 pb-15 max-[901px]:pt-10 max-[901px]:pb-12'

function isWorkspaceTab(value: string | null): value is WorkspaceTab {
  return (WORKSPACE_TABS as readonly string[]).includes(value ?? '')
}

/** The part of a query result a timeline source reports. */
const pick = ({ isLoading, isError, error, refetch }: Pick<UseQueryResult, 'isLoading' | 'isError' | 'error' | 'refetch'>) => ({
  isLoading,
  isError,
  error,
  refetch,
})

/** The page holds the notes and reasons typed on any tab until they are sent: a tab that closes loses its state. */
export function IncidentWorkspacePage() {
  const [drafts] = useState(createDrafts)
  return (
    <DraftsContext value={drafts}>
      <Workspace />
    </DraftsContext>
  )
}

function Workspace() {
  const { id = '' } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const requested = searchParams.get('tab')
  const tab: WorkspaceTab = isWorkspaceTab(requested) ? requested : DEFAULT_TAB

  const [selectedService, setSelectedService] = useState<Service | null>(null)
  // A link with ?ev= opens the drawer on that item.
  const [selectedEvidence, setSelectedEvidence] = useState(() => readEvidenceParam(searchParams))
  const [focusRequest, setFocusRequest] = useState(0)
  // Which run's evidence the drawer shows: the latest, or the earlier one kept after a failed re-run.
  const [drawerRun, setDrawerRun] = useState<'latest' | 'earlier'>('latest')
  const openerRef = useRef<HTMLElement | null>(null)

  const { run: streamRun, connectionState } = useIncidentStream(id)
  // While the event stream is down the page asks for the state instead, and says so.
  const pollMs = connectionState === 'reconnecting' ? POLL_MS : 0
  const incidentQuery = useIncident(id, pollMs)
  const latestInvestigation = incidentQuery.data?.latest_investigation ?? null
  const latestInvestigationId = latestInvestigation?.id ?? ''
  const investigationQuery = useInvestigation(latestInvestigationId, pollMs)
  // A re-run that ended without an answer: the newest earlier run's answer stays on the page, read-only.
  const keepEarlier =
    investigationQuery.data?.id === latestInvestigationId && keepsEarlierAnswer(investigationQuery.data ?? null)
  const runsQuery = useInvestigations(id, keepEarlier)
  const earlierId = keepEarlier ? (earlierRunId(runsQuery.data, latestInvestigationId) ?? '') : ''
  const earlierQuery = useInvestigation(earlierId)
  const earlier = earlierId ? (earlierQuery.data ?? null) : null
  const drawerShowsEarlier = drawerRun === 'earlier' && earlier !== null
  // The Actions tab labels an action an earlier run proposed, as the Diagnosis tab does.
  const earlierRuns: EarlierRuns | null = keepEarlier
    ? { latestId: latestInvestigationId, earlier: earlier?.hypotheses.length ? earlier : null, runs: runsQuery.data }
    : null
  const actionsQuery = useActions(id, pollMs)
  const freshFixes = useFreshFixes(actionsQuery.data)
  // The whole evidence list, once: the Signals tab, the Timeline's chips and the drawer all read it.
  const evidenceQuery = useEvidenceList(latestInvestigationId)
  const signals = useSignalsView({
    items: evidenceQuery.data,
    hypotheses: investigationQuery.data?.hypotheses,
    params: searchParams,
    // Filters change in place: they are not places to go back to.
    // Drawn at once: React Router builds a change on the address as last drawn, so one made before then undoes this one.
    setParams: (change) => setSearchParams(change, { replace: true, flushSync: true }),
    mapService: selectedService,
    selectedEvidence,
  })

  // The stream's steps, plus what the fetched incident says: they agree, or one is ahead of the other.
  const observedAt = incidentQuery.dataUpdatedAt
  const run = useMemo(
    () =>
      latestInvestigation
        ? reduceRun(streamRun, observeInvestigation(latestInvestigation, observedAt))
        : streamRun,
    [streamRun, latestInvestigation, observedAt],
  )
  const liveStepStatus = run.outcome ?? run.current
  // A failed run stopped at the last step the stream reported before it.
  const failedAt = run.outcome === 'failed' ? run.current : null

  // One click on a tab asks twice (Radix calls onValueChange on mousedown and again on focus) before the
  // URL has changed, and each ask would add a history entry. The tab asked for is kept until the URL
  // shows a tab again, so a click is one entry and Back takes one press.
  // A button on a tab that opens another one: focus follows to that tab, as its own button is gone.
  const openTabRef = useRef<HTMLButtonElement>(null)
  const focusTab = useRef<WorkspaceTab | null>(null)
  const requestedTab = useRef<WorkspaceTab | null>(null)
  useEffect(() => {
    if (focusTab.current === tab) openTabRef.current?.focus()
    focusTab.current = null
    requestedTab.current = null
  }, [tab])
  const selectTab = (value: string) => {
    if (!isWorkspaceTab(value) || value === tab || value === requestedTab.current) return
    requestedTab.current = value
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('tab', value)
      return next
    })
  }

  const openTab = (value: WorkspaceTab) => {
    focusTab.current = value
    selectTab(value)
  }

  // The URL follows the drawer without adding history entries.
  const showEvidence = (id: string | null) => {
    setSelectedEvidence(id)
    setSearchParams((prev) => withEvidenceParam(prev, id), { replace: true, flushSync: true })
  }

  const openEvidence = (which: 'latest' | 'earlier', evidenceId: string, opener?: HTMLElement) => {
    setDrawerRun(which)
    // The latest trigger gets focus back on close.
    openerRef.current = opener ?? null
    // Focus moves into the drawer only when it opens; a swap leaves it where the reader is.
    if (selectedEvidence === null) setFocusRequest((n) => n + 1)
    showEvidence(evidenceId)
  }
  const handleSelectEvidence: SelectEvidence = (...[evidenceId, , opener]) =>
    openEvidence('latest', evidenceId, opener)
  const handleSelectEarlierEvidence: SelectEvidence = (...[evidenceId, , opener]) =>
    openEvidence('earlier', evidenceId, opener)

  const closeEvidence = () => {
    // On a phone the page behind the drawer is inert until the drawer has closed, and a browser does not
    // focus inside an inert part of the page. Committing the close first lifts it, so focus can go back.
    flushSync(() => {
      showEvidence(null)
      setDrawerRun('latest')
    })
    returnFocus(openerRef.current)
  }

  if (incidentQuery.isLoading) {
    return (
      <>
        <Band tone="sky">
          <StreetColumn className="flex min-h-73 flex-col gap-4 pt-3">
            <p className="text-[17px]">Loading incident…</p>
          </StreetColumn>
        </Band>
        <Band tone="layer-3" className="min-h-135 flex-1" />
      </>
    )
  }

  // Only an incident that never loaded gives way to the error. A refresh that fails later (the API went
  // away while the page polls) keeps the incident on screen and says so below the header.
  if (!incidentQuery.data) {
    return (
      <Band tone="sky" ground>
        <StreetColumn className="flex flex-col items-start gap-5 pt-3.5 pb-13">
          <title>{pageTitle(`Incident ${id || 'unknown'}`)}</title>
          <h1 className="type-street-title wrap-anywhere">Incident {id || 'unknown'}</h1>
          <p className="text-[20px] wrap-anywhere">
            {incidentQuery.error instanceof Error
              ? incidentQuery.error.message
              : 'There is no incident with this ID.'}
          </p>
          <div className="flex flex-wrap gap-3">
            <Button asChild variant="solid" size="street">
              <Link to="/inbox">Back to inbox</Link>
            </Button>
            {/* Asking again does not help when the backend says there is no such incident. */}
            {incidentQuery.isError && !(incidentQuery.error instanceof ApiError && incidentQuery.error.status === 404) ? (
              <RetryButton onRetry={() => void incidentQuery.refetch()} />
            ) : null}
          </div>
        </StreetColumn>
      </Band>
    )
  }

  const { incident, alerts } = incidentQuery.data
  const investigation = investigationQuery.data?.id === latestInvestigationId &&
    investigationQuery.data.incident_id === incident.id ? investigationQuery.data : null
  const topAction = actionsInOrder(actionsQuery.data ?? []).at(0)
  /** The band right under the tabs: the open tab has its colour. */
  const firstBand: Record<WorkspaceTab, BandTone> = {
    diagnosis: 'layer-3',
    signals: 'paper',
    timeline: 'paper',
    actions: topAction ? actionBand(topAction) : 'paper',
    challenge: 'fog',
    'code-fix': 'paper',
  }
  // A verified fix stands on the header's own colour, so a ground line parts the two and the tab joins that.
  const onGround = firstBand[tab] === 'sky'
  // The map sets this filter, and has its own way out on Diagnosis.
  const showingOneService = selectedService ? (
    <div className="mb-6 flex flex-wrap items-center gap-3 text-[17px]">
      <span>
        Showing <span className="font-bold">{selectedService}</span>.
      </span>
      <Button type="button" variant="line" size="sm" onClick={() => setSelectedService(null)}>
        Show all services
      </Button>
    </div>
  ) : null

  return (
    // A clock the model wrote with no date is read on the incident's day (DESIGN.md, Times).
    <AiTextAnchor value={incident.opened_at}>
      <OpenEvidenceContext value={drawerShowsEarlier ? null : selectedEvidence}>
        <Tabs value={tab} onValueChange={selectTab} className="min-w-0 flex-1 gap-0">
          <Band tone="sky" ground={onGround}>
            <StreetColumn>
              <IncidentHeader
                incident={incident}
                investigation={investigation}
                liveStepStatus={liveStepStatus}
                failedAt={failedAt}
                tabHasSteps={(tab === 'actions' && topAction !== undefined) || (tab === 'code-fix' && !!latestInvestigationId)}
                connectionState={connectionState}
                runInProgress={runIsActive(run)}
                fixVerifiedAt={fixVerifiedAt(actionsQuery.data)}
                onOpenActions={() => selectTab('actions')}
              />
              {incidentQuery.isError ? (
                <div className="pt-5">
                  <RefreshFailed what="incident" error={incidentQuery.error} onRetry={() => void incidentQuery.refetch()} />
                </div>
              ) : null}
              {/* The tabs stand on the band's bottom edge; the open one has the colour of what is under it. */}
              <TabsList className="mt-7.5 flex w-full justify-start gap-1.5 overflow-x-auto overscroll-x-contain rounded-none bg-transparent p-0 group-data-horizontal/tabs:h-auto max-[901px]:gap-0">
                {WORKSPACE_TABS.map((t) => (
                  <TabsTrigger
                    ref={t === tab ? openTabRef : undefined}
                    key={t}
                    value={t}
                    data-band={t === tab && !onGround ? firstBand[t] : undefined}
                    className={cn(
                      'after:hidden h-auto flex-none rounded-t-chip rounded-b-none px-5.5 py-3.25 text-[17px] leading-normal font-bold text-ink not-data-active:hover:bg-current/10 hover:text-ink dark:hover:text-ink max-[901px]:px-2.75 max-[901px]:py-3 max-[901px]:text-[15px]',
                      onGround
                        ? 'data-active:bg-edge data-active:text-on-layer dark:data-active:text-on-layer'
                        : 'data-active:bg-(--band) data-active:text-(--on-band) dark:data-active:text-(--on-band)',
                    )}
                  >
                    {TAB_LABELS[t]}
                  </TabsTrigger>
                ))}
              </TabsList>
            </StreetColumn>
          </Band>

          <TabsContent value="diagnosis" className="flex flex-col text-base">
            {/* A run that is known to be in progress shows its steps at once, not a skeleton. */}
            {latestInvestigationId && investigationQuery.isLoading && !runIsActive(run) ? (
              <Band tone="layer-3" className="min-h-135">
                <StreetColumn className="pt-15">
                  <p className="text-[20px]">Loading diagnosis…</p>
                </StreetColumn>
              </Band>
            ) : (
              <DiagnosisTab
                onOpenCodeFix={() => openTab('code-fix')}
                onOpenChallenge={() => openTab('challenge')}
                incident={incident}
                investigation={investigation}
                loadError={investigationQuery.isError ? investigationQuery.error : null}
                onRetryLoad={() => void investigationQuery.refetch()}
                selectedService={selectedService}
                onSelectService={setSelectedService}
                onClearServiceFilter={() => setSelectedService(null)}
                selectedEvidenceId={selectedEvidence}
                onSelectEvidence={handleSelectEvidence}
                onOpenActions={() => selectTab('actions')}
                alerts={alerts}
                run={run}
                connectionState={connectionState}
                pollingMs={pollMs}
                earlier={earlier}
                onSelectEarlierEvidence={handleSelectEarlierEvidence}
                earlierOpenEvidence={drawerShowsEarlier ? selectedEvidence : null}
                runs={runsQuery.data}
              />
            )}
          </TabsContent>

          <TabsContent value="signals" className="flex flex-col text-base">
            <Band tone="paper" className="flex-1">
              <StreetColumn className={TAB_COLUMN}>
                {showingOneService}
              <SignalsTab
                investigationId={latestInvestigationId}
                query={{
                  items: evidenceQuery.data,
                  isLoading: evidenceQuery.isLoading,
                  isError: evidenceQuery.isError,
                  error: evidenceQuery.error,
                  refetch: evidenceQuery.refetch,
                }}
                citationsKnown={Boolean(investigationQuery.data)}
                view={signals}
                mapService={selectedService}
                onSelectEvidence={handleSelectEvidence}
                dataGaps={investigation?.data_gaps}
              />
              </StreetColumn>
            </Band>
          </TabsContent>

          <TabsContent value="timeline" className="flex flex-col text-base">
            <Band tone="paper" className="flex-1">
              <StreetColumn className={TAB_COLUMN}>
                {showingOneService}
              <TimelineTab
                alerts={alerts}
                investigation={investigation}
                actions={actionsQuery.data}
                evidence={evidenceQuery.data}
                sources={[
                  ...(latestInvestigationId
                    ? [{ name: 'investigation', ...pick(investigationQuery) }]
                    : []),
                  { name: 'actions', ...pick(actionsQuery) },
                ]}
                selectedService={selectedService}
                onClearService={() => setSelectedService(null)}
                onSelectEvidence={handleSelectEvidence}
              />
              </StreetColumn>
            </Band>
          </TabsContent>

          <TabsContent value="actions" className="flex flex-col text-base">
            <ActionsTab
              incidentId={incident.id}
              earlierRuns={earlierRuns}
              freshFixes={freshFixes}
              runInProgress={runIsActive(run)}
              onOpenCodeFix={() => openTab('code-fix')}
            />
          </TabsContent>
          <TabsContent value="challenge" className="flex flex-col text-base">
            <ChallengeTab
              investigation={investigation}
              earlier={earlier}
              run={run}
              loading={investigationQuery.isLoading}
              loadFailed={investigationQuery.isError}
              onRetryLoad={() => void investigationQuery.refetch()}
              selectedEvidenceId={drawerShowsEarlier ? null : selectedEvidence}
              earlierOpenEvidence={drawerShowsEarlier ? selectedEvidence : null}
              onSelectEvidence={handleSelectEvidence}
              onSelectEarlierEvidence={handleSelectEarlierEvidence}
            />
          </TabsContent>
          <TabsContent value="code-fix" className="flex min-w-0 flex-col text-base">
            <Band tone="paper" className="min-w-0 flex-1">
              <StreetColumn className={TAB_COLUMN}>
                <CodeFixTab
                  investigationId={latestInvestigationId}
                  incident={incident}
                  alerts={alerts}
                  investigation={investigation}
                  evidence={evidenceQuery.data ?? []}
                  onSelectEvidence={handleSelectEvidence}
                />
                <KnowledgeRules />
              </StreetColumn>
            </Band>
          </TabsContent>
        </Tabs>

        {/* Outside <main>, so a full-width drawer can make the page behind it inert (DESIGN.md). */}
        {createPortal(
          <EvidenceDrawer
            evidenceId={selectedEvidence}
            investigationId={drawerShowsEarlier ? earlier.id : latestInvestigationId}
            hypotheses={drawerShowsEarlier ? earlier.hypotheses : investigation?.hypotheses}
            run={drawerShowsEarlier ? earlier : investigation}
            order={tab === 'signals' && !drawerShowsEarlier ? signals.visibleIds : undefined}
            focusRequest={focusRequest}
            onStep={showEvidence}
            onClose={closeEvidence}
          />,
          document.body,
        )}
      </OpenEvidenceContext>
    </AiTextAnchor>
  )
}
