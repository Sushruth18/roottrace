import { Tile } from '@/components/incident/Tile'
import { capitalize } from '@/lib/statusStyles'
import type { IncidentSummary } from '@/types/api'
import { SERVICES } from '@/types/domain'

/** "gateway", "gateway and order", "gateway, order and payment". */
function listNames(names: readonly string[]): string {
  if (names.length < 2) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

/** The alert storm after the collapse: one incident, and what went into it. */
export function StormTile({
  incident,
  className,
}: {
  incident: IncidentSummary
  className?: string
}) {
  const { alert_count: count, services, id } = incident
  const quiet = SERVICES.filter((service) => !services.includes(service)).sort()

  return (
    <Tile title="Alert storm" className={className}>
      <p className="flex items-baseline gap-3">
        <span className="type-count text-ink">1</span>
        <span className="text-base font-bold text-ink-muted">incident</span>
      </p>
      <p className="mt-3 max-w-[60ch] text-[15px] wrap-anywhere text-ink-muted">
        <b className="text-ink">
          {count} {count === 1 ? 'alert' : 'alerts'}
        </b>
        {services.length > 0 ? (
          <>
            {' '}
            from <span translate="no">{listNames(services)}</span>
          </>
        ) : null}{' '}
        {count === 1 ? 'was' : 'were'} grouped into <b className="text-ink">{id}</b>.
        {quiet.length > 0 ? <> {capitalize(listNames(quiet))} stayed quiet.</> : null}
      </p>
    </Tile>
  )
}
