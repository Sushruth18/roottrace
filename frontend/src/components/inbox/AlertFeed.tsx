import { AlertRow } from '@/components/inbox/AlertRow'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { useAlerts } from '@/lib/queries'

export function AlertFeed({ className }: { className?: string }) {
  const { data: alerts, isLoading, isError, error } = useAlerts()

  return (
    <Card className={className}>
      <CardHeader className="space-y-2">
        <CardTitle className="text-sm font-medium">Alert feed</CardTitle>
        <CardDescription>Raw alerts grouped into incidents.</CardDescription>
      </CardHeader>

      <CardContent className="flex flex-1 flex-col">
        {isLoading ? (
          <div className="flex flex-col gap-4">
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton key={index} className="h-20 w-full" />
            ))}
          </div>
        ) : isError ? (
          <div className="flex min-h-24 flex-1 items-center justify-center rounded-md border border-critical/40 bg-critical/5 p-4 text-sm text-critical">
            {error instanceof Error ? error.message : 'Failed to load alerts.'}
          </div>
        ) : !alerts || alerts.length === 0 ? (
          <div className="flex min-h-24 flex-1 items-center justify-center rounded-md border border-dashed p-6 text-sm text-muted-foreground">
            No alerts received yet.
          </div>
        ) : (
          <ul className="flex flex-col gap-4">
            {alerts.map((alert) => (
              <AlertRow key={alert.id} alert={alert} />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
