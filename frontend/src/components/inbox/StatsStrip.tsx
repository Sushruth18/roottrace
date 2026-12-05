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

  const noiseLabel =
    stats && stats.noise_reduction !== null
      ? `${Math.round(stats.noise_reduction * 100)}% (${stats.alerts_last_hour} -> ${stats.incidents_last_hour})`
      : '—'

  const items = [
    {
      label: 'Open incidents',
      value: isError || !stats ? '—' : String(stats.open_incidents),
      subtext: 'unresolved incidents',
    },
    {
      label: 'Alerts (1h)',
      value: isError || !stats ? '—' : String(stats.alerts_last_hour),
      subtext: 'received in last hour',
    },
    {
      label: 'Incidents (1h)',
      value: isError || !stats ? '—' : String(stats.incidents_last_hour),
      subtext: 'grouped from recent alerts',
    },
    {
      label: 'Noise reduction',
      value: isError ? '—' : noiseLabel,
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
            <p className="mt-2 text-xs text-muted-foreground">{item.subtext}</p>
          </CardContent>
        </Card>
      ))}
    </section>
  )
}
