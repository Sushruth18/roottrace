import type { CSSProperties } from 'react'

import { Building, type BuildingState } from '@/components/street/Building'
import { columnVars, gridVars, lateVar, type StreetLayout } from '@/components/street/streetLayout'
import { shakeKey, useShakeOnce } from '@/components/street/useShakeOnce'
import { STREET_ORDER, type Street } from '@/lib/street'
import type { Service } from '@/types/api'

/** How far each building leans while it shakes, in degrees. */
const LEAN: Record<Service, number> = {
  gateway: -3,
  order: 2.5,
  payment: -2,
  inventory: 3,
  catalog: -3,
  auth: 2.5,
  postgres: -2,
}

function Plot({
  service,
  state,
  incidentId,
  layout,
}: {
  service: Service
  state: BuildingState
  /** The incident it shakes for. */
  incidentId: string | null
  layout: StreetLayout
}) {
  const shaking = state === 'shaking'
  const first = useShakeOnce(shaking && incidentId ? shakeKey(incidentId, service) : null)
  return (
    <li translate="no" className="street-plot" style={columnVars(layout, service)}>
      <div
        data-building={service}
        data-state={state}
        className="street-building"
        style={{ '--lean': shaking ? `${LEAN[service]}deg` : '0deg' } as CSSProperties}
      >
        <div className={first ? 'street-shake' : undefined} style={first ? lateVar(service) : undefined}>
          <Building service={service} state={state} />
        </div>
      </div>
    </li>
  )
}

/**
 * The seven buildings on the ground line. They are always the same seven list items in the same order, placed by
 * grid column, so a building that stops shaking straightens where it stands instead of being drawn again.
 */
export function StreetRow({ street, layout }: { street: Street | null; layout: StreetLayout }) {
  const incidentOf = (service: Service) =>
    street?.open.find((item) => item.shaking.includes(service))?.incident.id ?? null
  const stateOf = (service: Service): BuildingState => {
    if (street?.shaking.includes(service)) return 'shaking'
    return street && (street.sure || street.still.includes(service)) ? 'still' : 'unknown'
  }
  return (
    <ul aria-label="The parts of the shop" data-tight={layout.tight || undefined} className="street-row" style={gridVars(layout)}>
      {STREET_ORDER.map((service) => (
        <Plot
          key={service}
          service={service}
          state={stateOf(service)}
          incidentId={incidentOf(service)}
          layout={layout}
        />
      ))}
    </ul>
  )
}

/** The names on the ground, where the buildings are too small for a readable sign (street.css shows them then). */
export function GroundNames({ layout }: { layout: StreetLayout }) {
  return (
    <div aria-hidden="true" className="street-names">
      <div data-tight={layout.tight || undefined} className="street-column street-names-row" style={gridVars(layout)}>
        {STREET_ORDER.map((service) => (
          <span key={service} translate="no" style={columnVars(layout, service)} className="street-name">
            <span>{service}</span>
          </span>
        ))}
      </div>
    </div>
  )
}

/** The moon and stars over the street, at night on a wide window. The one drawing that stands for nothing. */
export function NightSky() {
  return (
    <svg viewBox="0 0 420 130" aria-hidden="true" focusable="false" className="street-moon">
      <path d="M236 24a30 30 0 1 0 22 50 25 25 0 0 1-22-50z" fill="var(--rt-moon)" />
      <g fill="var(--rt-star)">
        <circle cx="20" cy="40" r="2.5" />
        <circle cx="84" cy="96" r="2" />
        <circle cx="130" cy="22" r="2" />
        <circle cx="178" cy="74" r="2.5" />
        <circle cx="306" cy="30" r="2" />
        <circle cx="352" cy="92" r="2.5" />
        <circle cx="402" cy="50" r="2" />
      </g>
    </svg>
  )
}
