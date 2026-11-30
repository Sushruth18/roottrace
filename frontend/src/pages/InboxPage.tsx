import { PageHeader } from '@/components/layout/PageHeader'
import { PlaceholderPanel } from '@/components/layout/PlaceholderPanel'
import { Button } from '@/components/ui/button'

const STATS = ['Open incidents', 'Firing alerts', 'Awaiting review', 'Gemini calls today']

export function InboxPage() {
  return (
    <>
      <PageHeader
        title="Inbox"
        subtitle="Alert storms grouped into incidents."
        actions={
          <Button variant="outline" disabled>
            Submit alert
          </Button>
        }
      />

      {/* StatsStrip */}
      <section aria-label="Stats" className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {STATS.map((label) => (
          <div key={label} className="rounded-lg border bg-card px-4 py-4">
            <p className="text-xs text-muted-foreground">{label}</p>
            <p className="mt-2 font-mono text-2xl font-medium">—</p>
          </div>
        ))}
      </section>

      <div className="grid flex-1 gap-6 lg:grid-cols-3">
        <PlaceholderPanel
          title="Incidents"
          note="IncidentList → IncidentRow"
          className="lg:col-span-2"
        />
        <PlaceholderPanel title="Alert feed" note="AlertFeed → AlertRow" />
      </div>
    </>
  )
}
