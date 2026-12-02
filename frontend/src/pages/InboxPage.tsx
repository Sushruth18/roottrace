import { AlertFeed } from '@/components/inbox/AlertFeed'
import { IncidentList } from '@/components/inbox/IncidentList'
import { StatsStrip } from '@/components/inbox/StatsStrip'
import { SubmitAlertDialog } from '@/components/inbox/SubmitAlertDialog'
import { PageHeader } from '@/components/layout/PageHeader'
import { useStats } from '@/lib/queries'

export function InboxPage() {
  const { data: stats, isLoading: statsLoading, isError: statsError } = useStats()

  return (
    <>
      <PageHeader
        title="Inbox"
        subtitle="Alert storms grouped into incidents."
        actions={<SubmitAlertDialog />}
      />

      <StatsStrip stats={stats} isLoading={statsLoading} isError={statsError} />

      <div className="grid flex-1 gap-6 lg:grid-cols-3">
        <IncidentList className="lg:col-span-2" />
        <AlertFeed />
      </div>
    </>
  )
}
