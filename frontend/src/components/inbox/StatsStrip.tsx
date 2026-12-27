import { plural } from '@/lib/words'
import type { InboxStats } from '@/types/api'

interface StatsStripProps {
  stats?: InboxStats
  isLoading: boolean
  isError: boolean
}

/** One sentence instead of stat tiles: how many alerts became how many incidents. */
export function StatsStrip({ stats, isLoading, isError }: StatsStripProps) {
  let sentence: string
  if (isLoading) {
    sentence = 'Counting alerts from the last hour…'
  } else if (isError || !stats) {
    sentence = 'Alert counts are unavailable. The lists below still load on their own.'
  } else if (stats.alerts_last_hour === 0) {
    sentence =
      stats.open_incidents > 0
        ? `No alerts in the last hour. ${plural(stats.open_incidents, 'open incident')}.`
        : 'No alerts in the last hour. All incidents resolved.'
  } else {
    // incidents_last_hour is what the last hour's alerts were grouped into;
    // open_incidents counts every unresolved incident, of any age.
    sentence =
      `${plural(stats.alerts_last_hour, 'alert')} in the last hour, grouped into ` +
      `${plural(stats.incidents_last_hour, 'incident')} ` +
      `(${stats.open_incidents} open in total).`
  }

  return (
    <p aria-live="polite" className="max-w-prose text-base">
      {sentence}
    </p>
  )
}
