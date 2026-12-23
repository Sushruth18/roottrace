import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import type { UseQueryResult } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { EvidenceDrawer } from '@/components/evidence/EvidenceDrawer'
import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import { IncidentHeader } from '@/components/incident/IncidentHeader'
import { SignalsTab } from '@/components/incident/SignalsTab'
import { TimelineTab } from '@/components/incident/TimelineTab'
import { PageHeader } from '@/components/layout/PageHeader'
import { RefreshFailed } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { AiTextAnchor } from '@/lib/aiTextTimes'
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
import { useIncidentStream } from '@/lib/useIncidentStream'
import { useSignalsView } from '@/lib/useSignalsView'
import type { Service } from '@/types/api'
import { WORKSPACE_TABS, type WorkspaceTab } from '@/types/domain'

const DEFAULT_TAB: WorkspaceTab = 'diagnosis'

const TAB_LABELS: Record<WorkspaceTab, string> = {
  diagnosis: 'Diagnosis',
  signals: 'Signals',
  timeline: 'Timeline',
  actions: 'Actions',
}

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

export function IncidentWorkspacePage() {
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
  // The whole evidence list, once: the Signals tab, the Timeline's chips and the drawer all read it.
  const evidenceQuery = useEvidenceList(latestInvestigationId)
  const signals = useSignalsView({
    items: evidenceQuery.data,
    hypotheses: investigationQuery.data?.hypotheses,
    params: searchParams,
    // Filters change in place: they are not places to go back to.
    setParams: (next) => setSearchParams(next, { replace: true }),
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
  const requestedTab = useRef<WorkspaceTab | null>(null)
  useEffect(() => {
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

  // The URL follows the drawer without adding history entries.
  const showEvidence = (id: string | null) => {
    setSelectedEvidence(id)
    setSearchParams((prev) => withEvidenceParam(prev, id), { replace: true })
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
      <div className="flex flex-col gap-6">
        <p className="text-sm text-muted-foreground">Loading incident…</p>
        <Skeleton className="h-28 w-full" />
        <div className="grid flex-1 grid-cols-[7fr_5fr] gap-4 max-[1100px]:grid-cols-1">
          <Skeleton className="h-[460px] w-full" />
          <Skeleton className="h-96 w-full" />
        </div>
      </div>
    )
  }

  // Only an incident that never loaded gives way to the error. A refresh that fails later (the API went
  // away while the page polls) keeps the incident on screen and says so below the header.
  if (!incidentQuery.data) {
    return (
      <>
        <PageHeader
          title={`Incident ${id || 'unknown'}`}
          subtitle={
            incidentQuery.error instanceof Error
              ? incidentQuery.error.message
              : 'There is no incident with this ID.'
          }
        />
        <div>
          <Button asChild>
            <Link to="/inbox">Back to inbox</Link>
          </Button>
        </div>
      </>
    )
  }

  const { incident, alerts } = incidentQuery.data
  const investigation = latestInvestigationId ? (investigationQuery.data ?? null) : null

  return (
    // A clock the model wrote with no date is read on the incident's day (DESIGN.md, Times).
    <AiTextAnchor value={incident.opened_at}>
      <OpenEvidenceContext value={drawerShowsEarlier ? null : selectedEvidence}>
        <div className="mx-auto flex w-full max-w-[1432px] flex-col">
          <IncidentHeader
            incident={incident}
            investigation={investigation}
            liveStepStatus={liveStepStatus}
            failedAt={failedAt}
            connectionState={connectionState}
            runInProgress={runIsActive(run)}
          />
          {incidentQuery.isError ? (
            <div className="mb-4">
              <RefreshFailed what="incident" error={incidentQuery.error} onRetry={() => void incidentQuery.refetch()} />
            </div>
          ) : null}

          <Tabs value={tab} onValueChange={selectTab} className="min-w-0 gap-4">
            <TabsList variant="line" className="w-full justify-start overflow-x-auto overscroll-x-contain border-b border-line pb-1 group-data-horizontal/tabs:h-10">
              {WORKSPACE_TABS.map((t) => (
                <TabsTrigger key={t} value={t} className="flex-none px-3">
                  {TAB_LABELS[t]}
                </TabsTrigger>
              ))}
            </TabsList>

            {/* The map sets the filter. It has its own way out on Diagnosis; a bar there would push it
                down as it is clicked. */}
            {selectedService && (tab === 'signals' || tab === 'timeline') ? (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-ink">
                  Showing <span className="font-bold">{selectedService}</span>.
                </span>
                <Button type="button" variant="ghost" size="xs" onClick={() => setSelectedService(null)}>
                  Show all services
                </Button>
              </div>
            ) : null}

            <TabsContent value="diagnosis">
              {/* A run that is known to be in progress shows its Investigating tile at once, not a skeleton. */}
              {latestInvestigationId && investigationQuery.isLoading && !runIsActive(run) ? (
                <div className="grid gap-4">
                  <p className="text-sm text-muted-foreground">Loading diagnosis…</p>
                  <Skeleton className="h-32 w-full" />
                  <Skeleton className="h-64 w-full" />
                </div>
              ) : (
                <DiagnosisTab
                  incident={incident}
                  investigation={investigation}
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

            <TabsContent value="signals" className="grid grid-cols-1 gap-8">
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
            </TabsContent>

            <TabsContent value="timeline" className="grid grid-cols-1 gap-8">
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
            </TabsContent>

            <TabsContent value="actions" className="grid grid-cols-1 gap-8">
              <ActionsTab incidentId={incident.id} earlierRuns={earlierRuns} />
            </TabsContent>
          </Tabs>

          {/* Outside <main>, so a full-width drawer can make the page behind it inert (DESIGN.md). */}
          {createPortal(
            <EvidenceDrawer
              evidenceId={selectedEvidence}
              investigationId={drawerShowsEarlier ? earlier.id : latestInvestigationId}
              hypotheses={drawerShowsEarlier ? earlier.hypotheses : investigation?.hypotheses}
              order={tab === 'signals' && !drawerShowsEarlier ? signals.visibleIds : undefined}
              focusRequest={focusRequest}
              onStep={showEvidence}
              onClose={closeEvidence}
            />,
            document.body,
          )}
        </div>
      </OpenEvidenceContext>
    </AiTextAnchor>
  )
}
