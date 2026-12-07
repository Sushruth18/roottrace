import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { EvidenceDrawer } from '@/components/evidence/EvidenceDrawer'
import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import { IncidentHeader } from '@/components/incident/IncidentHeader'
import { ServiceMap } from '@/components/incident/ServiceMap'
import { SignalsTab } from '@/components/incident/SignalsTab'
import { TimelineTab } from '@/components/incident/TimelineTab'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useActions, useIncident, useInvestigation } from '@/lib/queries'
import { useIncidentStream } from '@/lib/useIncidentStream'
import type { CitationVerification, Service } from '@/types/api'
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

export function IncidentWorkspacePage() {
  const { id = '' } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const requested = searchParams.get('tab')
  const tab: WorkspaceTab = isWorkspaceTab(requested) ? requested : DEFAULT_TAB

  const [selectedService, setSelectedService] = useState<Service | null>(null)
  const [selectedEvidence, setSelectedEvidence] = useState<{
    id: string
    verification?: CitationVerification
  } | null>(null)

  const incidentQuery = useIncident(id)
  const latestInvestigationId = incidentQuery.data?.latest_investigation?.id ?? ''
  const investigationQuery = useInvestigation(latestInvestigationId)
  const actionsQuery = useActions(id)
  const { liveStepStatus, connectionState } = useIncidentStream(id)

  const selectTab = (value: string) => {
    if (!isWorkspaceTab(value)) return
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('tab', value)
      return next
    })
  }

  const handleSelectEvidence = (evidenceId: string, verification?: CitationVerification) => {
    setSelectedEvidence({ id: evidenceId, verification })
  }

  if (incidentQuery.isLoading) {
    return (
      <div className="flex flex-col gap-6">
        <Skeleton className="h-28 w-full" />
        <div className="grid flex-1 gap-6 lg:grid-cols-[320px_1fr]">
          <Skeleton className="h-[460px] w-full" />
          <Skeleton className="h-96 w-full" />
        </div>
      </div>
    )
  }

  if (incidentQuery.isError || !incidentQuery.data) {
    return (
      <>
        <PageHeader
          title={`Incident ${id || 'unknown'}`}
          subtitle={
            incidentQuery.error instanceof Error
              ? incidentQuery.error.message
              : 'Incident could not be found.'
          }
        />
        <div>
          <Button asChild>
            <Link to="/">Back to Inbox</Link>
          </Button>
        </div>
      </>
    )
  }

  const { incident, alerts } = incidentQuery.data
  const investigation = latestInvestigationId ? (investigationQuery.data ?? null) : null

  return (
    <>
      <IncidentHeader
        incident={incident}
        investigation={investigation}
        liveStepStatus={liveStepStatus}
        connectionState={connectionState}
      />

      <div className="grid flex-1 gap-6 lg:grid-cols-[320px_1fr]">
        <ServiceMap
          incidentId={incident.id}
          selectedService={selectedService}
          onSelectService={setSelectedService}
        />

        <Tabs value={tab} onValueChange={selectTab} className="gap-4">
          <TabsList>
            {WORKSPACE_TABS.map((t) => (
              <TabsTrigger key={t} value={t}>
                {TAB_LABELS[t]}
              </TabsTrigger>
            ))}
          </TabsList>

          <TabsContent value="diagnosis">
            {latestInvestigationId && investigationQuery.isLoading ? (
              <div className="grid gap-4">
                <Skeleton className="h-32 w-full" />
                <Skeleton className="h-64 w-full" />
              </div>
            ) : (
              <DiagnosisTab
                incident={incident}
                investigation={investigation}
                selectedService={selectedService}
                onClearServiceFilter={() => setSelectedService(null)}
                onSelectEvidence={handleSelectEvidence}
              />
            )}
          </TabsContent>

          <TabsContent value="signals" className="grid gap-4">
            <SignalsTab
              investigationId={investigation?.id ?? ''}
              selectedService={selectedService}
              onSelectEvidence={handleSelectEvidence}
            />
          </TabsContent>

          <TabsContent value="timeline" className="grid gap-4">
            <TimelineTab
              alerts={alerts}
              investigation={investigation}
              actions={actionsQuery.data}
              selectedService={selectedService}
              onSelectEvidence={handleSelectEvidence}
            />
          </TabsContent>

          <TabsContent value="actions" className="grid gap-4">
            <ActionsTab incidentId={incident.id} />
          </TabsContent>
        </Tabs>
      </div>

      <EvidenceDrawer
        open={selectedEvidence !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedEvidence(null)
        }}
        investigationId={investigation?.id ?? ''}
        evidenceId={selectedEvidence?.id ?? null}
        verification={selectedEvidence?.verification}
      />
    </>
  )
}
