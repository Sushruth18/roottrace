import { useEffect, useState, type CSSProperties } from 'react'
import { AlertTriangleIcon, InfoIcon, SquareIcon } from 'lucide-react'

import { Tile } from '@/components/incident/Tile'
import { capitalize } from '@/lib/statusStyles'
import { formatIstTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import { listNames } from '@/lib/words'
import type { Alert, AlertSeverity, IncidentSummary } from '@/types/api'
import { SERVICES } from '@/types/domain'

// Severity by shape as well as colour: a filled square for critical, a triangle for warning.
const SEVERITY: Record<AlertSeverity, { Icon: typeof SquareIcon; label: string; style: string }> = {
  critical: { Icon: SquareIcon, label: 'Critical', style: 'fill-critical text-critical' },
  warning: { Icon: AlertTriangleIcon, label: 'Warning', style: 'text-warning' },
  info: { Icon: InfoIcon, label: 'Info', style: 'text-ink-muted' },
}

/** For the whole visit: the alerts each incident's storm has already shown. */
const shownByIncident = new Map<string, ReadonlySet<string>>()

/** How the rows of one drawn storm come in. Fixed per row, so a running entrance is never cut or retimed. */
interface Entrance {
  incidentId: string
  /** Rows on screen before this tile was drawn (a return to the tab): they stay still. */
  shownBefore: ReadonlySet<string>
  /** On the storm's first draw only: its rows and their place in the stagger. */
  staggered: ReadonlyMap<string, number>
  /** False while a first draw had no rows yet, so the first rows to arrive still get the stagger. */
  settled: boolean
}

function entranceFor(incidentId: string, ordered: Alert[]): Entrance {
  const shownBefore = shownByIncident.get(incidentId)
  if (shownBefore) return { incidentId, shownBefore, staggered: new Map(), settled: true }
  return {
    incidentId,
    shownBefore: new Set(),
    staggered: new Map(ordered.map((alert, index) => [alert.id, Math.min(index, 11)])),
    settled: ordered.length > 0,
  }
}

/**
 * The staggered entrance plays only the first time an incident's storm is drawn (DESIGN.md, Motion). Coming
 * back to the tab draws it again with nothing moving, and an alert that joins later lands without a delay.
 */
function useRowEntrance(incidentId: string, ordered: Alert[]) {
  const [entrance, setEntrance] = useState(() => entranceFor(incidentId, ordered))
  let current = entrance
  if (entrance.incidentId !== incidentId || (!entrance.settled && ordered.length > 0)) {
    current = entranceFor(incidentId, ordered)
    setEntrance(current)
  }

  // After every render: what is on screen now has been shown, for the next time the tile is drawn.
  const ids = ordered.map((alert) => alert.id).join(' ')
  useEffect(() => {
    if (ids === '') return
    shownByIncident.set(incidentId, new Set([...(shownByIncident.get(incidentId) ?? []), ...ids.split(' ')]))
  }, [incidentId, ids])

  return (id: string): { className?: string; style?: CSSProperties } => {
    if (current.shownBefore.has(id)) return {}
    const slot = current.staggered.get(id)
    return { className: 'rt-row-in', style: slot === undefined ? undefined : ({ '--i': slot } as CSSProperties) }
  }
}

/** The storm while the investigation runs: every alert, landing in order, under the live count. */
function FiringStorm({ incident, alerts }: { incident: IncidentSummary; alerts: Alert[] }) {
  const ordered = [...alerts].sort((a, b) => a.started_at.localeCompare(b.started_at))
  const rowEntrance = useRowEntrance(incident.id, ordered)
  return (
    <>
      <p className="flex items-baseline gap-3">
        <span className="type-count text-critical-text tabular-nums">{incident.alert_count}</span>
        <span className="text-base font-bold text-ink-muted">
          {incident.alert_count === 1 ? 'alert' : 'alerts'}, not yet one incident
        </span>
      </p>
      <ul className="mt-4 grid grid-cols-2 gap-x-8 gap-y-1 max-[1100px]:grid-cols-1">
        {ordered.map((alert) => {
          const { Icon, label, style } = SEVERITY[alert.severity]
          const entrance = rowEntrance(alert.id)
          return (
            <li
              key={alert.id}
              style={entrance.style}
              className={cn(entrance.className, 'flex min-w-0 items-baseline gap-2.5 border-t border-line py-2 text-sm')}
            >
              <time dateTime={alert.started_at} className="shrink-0 font-mono text-[13px] text-ink-muted">
                {formatIstTime(alert.started_at)}
              </time>
              <Icon aria-hidden className={cn('size-3.5 shrink-0 translate-y-0.5', style)} />
              <span className="sr-only">{label}</span>
              <span className="min-w-0 wrap-anywhere text-ink">
                <b>{alert.name}</b>
                {alert.service && !alert.summary?.startsWith(alert.service) ? (
                  <>
                    {' '}
                    <span translate="no" className="text-ink-muted">
                      {alert.service}
                    </span>
                  </>
                ) : null}
                {alert.summary ? <span className="text-ink-muted"> {alert.summary}</span> : null}
              </span>
            </li>
          )
        })}
      </ul>
    </>
  )
}

/** The alert storm after the collapse: one incident, and what went into it. */
export function StormTile({
  incident,
  className,
  alerts,
  stillFiring = false,
}: {
  incident: IncidentSummary
  className?: string
  /** Given while the investigation runs: the tile lists the alerts instead of the one incident. */
  alerts?: Alert[]
  /** Some of the incident's alerts still fire: more may join it, so a service without one is quiet only so far. */
  stillFiring?: boolean
}) {
  const { alert_count: count, services, id } = incident
  const quiet = SERVICES.filter((service) => !services.includes(service)).sort()

  if (alerts) {
    return (
      <Tile title="Alert storm" className={className}>
        <FiringStorm incident={incident} alerts={alerts} />
      </Tile>
    )
  }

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
        {quiet.length === 0 ? null : stillFiring ? (
          <>
            {' '}
            No alerts from <span translate="no">{listNames(quiet)}</span> so far.
          </>
        ) : (
          <> {capitalize(listNames(quiet))} stayed quiet.</>
        )}
      </p>
    </Tile>
  )
}
