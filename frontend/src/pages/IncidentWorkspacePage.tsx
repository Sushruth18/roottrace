import { RotateCwIcon } from 'lucide-react'
import { useParams, useSearchParams } from 'react-router'

import { PageHeader } from '@/components/layout/PageHeader'
import { PlaceholderPanel } from '@/components/layout/PlaceholderPanel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { WORKSPACE_TABS, type WorkspaceTab } from '@/types/domain'

const DEFAULT_TAB: WorkspaceTab = 'diagnosis'

const STEPS = ['Grouped', 'Investigated', 'Human review', 'Action approved', 'Verified']

const TAB_PANELS: Record<WorkspaceTab, { label: string; panels: [string, string][] }> = {
  diagnosis: {
    label: 'Diagnosis',
    panels: [
      ['Hypotheses', 'HypothesisCard × 1–3, ranked'],
      ["What we don't know", 'UncertaintyPanel (always visible)'],
      ['Considered changes', 'ConsideredChangesList'],
      ['Review', 'ReviewBar'],
      ['Gemini call log', 'GeminiCallLog'],
    ],
  },
  signals: { label: 'Signals', panels: [['Signals', 'SignalsTab: metrics, log clusters, traces']] },
  timeline: { label: 'Timeline', panels: [['Timeline', 'TimelineTab: alerts, changes, events']] },
  actions: {
    label: 'Actions',
    panels: [
      ['Proposed action', 'ActionCard'],
      ['Dry run', 'DryRunDiff'],
      ['Verification', 'VerificationStatus'],
    ],
  },
}

function isWorkspaceTab(value: string | null): value is WorkspaceTab {
  return (WORKSPACE_TABS as readonly string[]).includes(value ?? '')
}

export function IncidentWorkspacePage() {
  const { id = '' } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const requested = searchParams.get('tab')
  const tab: WorkspaceTab = isWorkspaceTab(requested) ? requested : DEFAULT_TAB

  const selectTab = (value: string) => {
    if (!isWorkspaceTab(value)) return
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('tab', value)
      return next
    })
  }

  return (
    <>
      {/* IncidentHeader */}
      <PageHeader
        title={`Incident ${id}`}
        actions={
          <Button variant="outline" disabled>
            <RotateCwIcon />
            Re-run investigation
          </Button>
        }
      />
      <div className="-mt-4 mb-6 flex flex-wrap items-center gap-4">
        <Badge variant="outline" className="text-muted-foreground">
          status: —
        </Badge>
        <ol aria-label="Progress" className="flex flex-wrap items-center gap-2">
          {STEPS.map((step, i) => (
            <li key={step} className="flex items-center gap-2 text-xs text-muted-foreground">
              <span className="flex size-6 items-center justify-center rounded-full border font-mono">
                {i + 1}
              </span>
              {step}
              {i < STEPS.length - 1 ? <span aria-hidden className="h-px w-4 bg-border" /> : null}
            </li>
          ))}
        </ol>
      </div>

      <div className="grid flex-1 gap-6 lg:grid-cols-[320px_1fr]">
        <PlaceholderPanel title="Service map" note="ServiceMap: origin vs symptom services" />

        <Tabs value={tab} onValueChange={selectTab} className="gap-4">
          <TabsList>
            {WORKSPACE_TABS.map((t) => (
              <TabsTrigger key={t} value={t}>
                {TAB_PANELS[t].label}
              </TabsTrigger>
            ))}
          </TabsList>
          {WORKSPACE_TABS.map((t) => (
            <TabsContent key={t} value={t} className="grid gap-4">
              {TAB_PANELS[t].panels.map(([title, note]) => (
                <PlaceholderPanel key={title} title={title} note={note} />
              ))}
            </TabsContent>
          ))}
        </Tabs>
      </div>
    </>
  )
}
