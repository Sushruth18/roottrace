import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import type { InboxStats } from '@/types/api'

interface StatsStripProps {
  stats?: InboxStats
  isLoading: boolean
  isError: boolean
}

export function StatsStrip({ stats, isLoading, isError }: StatsStripProps) {
  if (isLoading) {
    return (
      <section aria-label="Stats" className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Card key={index} className="gap-2 py-4">
            <CardContent className="px-4">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="mt-2 h-8 w-20" />
            </CardContent>
          </Card>
        ))}
      </section>
    )
  }

  const incidentWord = stats?.total_incidents === 1 ? 'incident' : 'incidents'
  const alertWord = stats?.total_alerts === 1 ? 'alert' : 'alerts'
  const noiseRatio = stats
    ? `${stats.total_alerts} ${alertWord} -> ${stats.total_incidents} ${incidentWord}`
    : '—'

  const items = [
    {
      label: 'Open incidents',
      value: isError || !stats ? '—' : String(stats.open_incidents),
      subtext: stats ? `${stats.total_incidents} total` : undefined,
    },
    {
      label: 'Firing alerts',
      value: isError || !stats ? '—' : String(stats.firing_alerts),
      subtext: stats ? `${stats.total_alerts} total` : undefined,
    },
    {
      label: 'Awaiting review',
      value: isError || !stats ? '—' : String(stats.awaiting_review),
      subtext: 'human decision required',
    },
    {
      label: 'Noise reduction',
      value: isError ? '—' : noiseRatio,
      subtext: 'alert grouping ratio',
    },
  ]

  return (
    <section aria-label="Stats" className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
      {items.map((item) => (
        <Card key={item.label} className="gap-2 py-4">
          <CardContent className="px-4">
            <p className="text-xs text-muted-foreground">{item.label}</p>
            <p className="mt-2 font-mono text-xl font-medium text-foreground">{item.value}</p>
            {item.subtext ? (
              <p className="mt-2 text-xs text-muted-foreground">{item.subtext}</p>
            ) : null}
          </CardContent>
        </Card>
      ))}
    </section>
  )
}
