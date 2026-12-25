import { Fragment, type CSSProperties, type ReactNode } from 'react'
import { Link } from 'react-router'

import { END_CRACK } from '@/components/landing/crackPaths'
import { Band, StreetColumn } from '@/components/street/Band'
import { Label } from '@/components/street/Label'
import { SEVERITY_LABEL_TONE, STATUS_LABEL_TONE } from '@/components/street/labelTones'
import { columnVars, gridVars, type StreetGroup, type StreetLayout } from '@/components/street/streetLayout'
import { Button } from '@/components/ui/button'
import { AUTO_CLOSE_GRACE_MIN } from '@/lib/alertGrouping'
import { INCIDENT_STATUS_LABELS, SEVERITY_LABELS } from '@/lib/statusStyles'
import type { Street, StreetIncident } from '@/lib/street'
import { formatIstMinute } from '@/lib/time'
import { listNames, plural } from '@/lib/words'
import type { Service } from '@/types/api'

/**
 * One crack per building of an open incident, open while the building shakes. It closes from the bottom up when
 * the building stops, like the landing page's, and is that crack's own outline.
 */
function Cracks({ groups, layout, className }: { groups: StreetGroup[]; layout: StreetLayout; className: string }) {
  return (
    <div aria-hidden="true" className={className}>
      {groups.flatMap(({ item }) =>
        (item?.services ?? []).map((service, i) => (
          <svg
            key={service}
            data-crack={service}
            data-open={item?.shaking.includes(service) || undefined}
            viewBox="0 0 120 252"
            preserveAspectRatio="none"
            focusable="false"
            className="street-crack"
            style={columnVars(layout, service)}
            fill={item?.incident.status === 'diagnosed' ? 'var(--rt-glow)' : 'var(--rt-alarm)'}
          >
            <path d={END_CRACK} transform={i % 2 ? 'matrix(-1 0 0 1 120 0)' : undefined} />
          </svg>
        )),
      )}
    </div>
  )
}

function Card({ children }: { children: ReactNode }) {
  return (
    <div data-band="layer-3" className="flex flex-1 flex-col gap-3.5 rounded-chip px-6 pt-5.5 pb-6.5">
      {children}
    </div>
  )
}

function Names({ services, joiner }: { services: readonly Service[]; joiner: 'and' | 'or' }) {
  return <span translate="no">{listNames(services, joiner)}</span>
}

/** "HighErrorRate" may break before a capital, not in the middle of a word. The text itself does not change. */
function BreakableName({ text }: { text: string }) {
  return text.split(/(?<=[a-z0-9])(?=[A-Z])/).map((part, i) => (
    <Fragment key={i}>
      {i > 0 ? <wbr /> : null}
      {part}
    </Fragment>
  ))
}

/** An open incident. Its services are named here too, so nothing rests on the drawing above it. */
function IncidentCard({ item }: { item: StreetIncident }) {
  const { incident, stopped } = item
  const ready = incident.status === 'diagnosed'
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <span translate="no" className="font-mono text-base font-medium">
          {incident.id}
        </span>
        <Label tone={SEVERITY_LABEL_TONE[incident.severity]}>{SEVERITY_LABELS[incident.severity]}</Label>
        <Label tone={STATUS_LABEL_TONE[incident.status]}>{INCIDENT_STATUS_LABELS[incident.status]}</Label>
      </div>
      <h2 className="type-street-card-title wrap-anywhere">
        <BreakableName text={incident.title} />
      </h2>
      <p className="text-base wrap-anywhere">
        {plural(incident.alert_count, 'alert')}
        {incident.services.length > 0 ? (
          <>
            {' '}
            on <Names services={incident.services} joiner="and" />
          </>
        ) : null}
        . Opened {formatIstMinute(incident.opened_at)} IST.
      </p>
      {stopped ? (
        <p className="text-base font-bold">
          The alerts have stopped. It closes by itself after {AUTO_CLOSE_GRACE_MIN} quiet minutes.
        </p>
      ) : null}
      <div className="mt-auto pt-1.5">
        <Button asChild variant="chalk" size="street">
          <Link to={`/incidents/${incident.id}`}>
            {ready ? 'See the result' : 'Open the incident'}
            <span className="sr-only"> for {incident.id}</span>
          </Link>
        </Button>
      </div>
    </Card>
  )
}

function StillCard({ services }: { services: readonly Service[] }) {
  return (
    <Card>
      <h2 className="type-street-card-title">Standing still</h2>
      <p className="text-[18px] wrap-anywhere">
        No open incidents on <Names services={services} joiner="or" />.
      </p>
    </Card>
  )
}

/** Under the ground line: a card per open incident, with the cracks that lead down to it. */
export function Underground({ street, layout }: { street: Street; layout: StreetLayout }) {
  if (street.open.length === 0) return null

  if (street.crowded) {
    return (
      <Band as="section" tone="layer-1" aria-label="Open incidents">
        <StreetColumn className="pt-11 pb-13">
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,290px),1fr))] gap-5">
            {street.open.map((item) => (
              <li key={item.incident.id} className="street-card">
                <IncidentCard item={item} />
              </li>
            ))}
          </ul>
        </StreetColumn>
      </Band>
    )
  }

  const { groups } = layout
  return (
    <Band as="section" tone="layer-1" aria-label="Open incidents">
      <StreetColumn className="pb-13">
        <div data-tight={layout.tight || undefined} className="street-cards" style={gridVars(layout)}>
          <Cracks groups={groups} layout={layout} className="street-cracks street-cracks-wide" />
          {groups.map((group, i) => (
            <div
              key={group.key}
              data-still={group.item === null || undefined}
              className="street-card"
              style={{ '--span': group.span } as CSSProperties}
            >
              {/* Stacked, the cracks to the cards further down pass behind this one. */}
              <Cracks groups={groups.slice(i)} layout={layout} className="street-cracks street-cracks-stacked" />
              {group.item ? <IncidentCard item={group.item} /> : <StillCard services={group.services} />}
            </div>
          ))}
        </div>
      </StreetColumn>
    </Band>
  )
}
