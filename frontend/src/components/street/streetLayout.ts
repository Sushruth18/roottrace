/**
 * Where the buildings, cracks and cards stand. They share one set of grid columns, so a card is always under its
 * own buildings. A group is an incident with its buildings, or the ones that stand still.
 */
import type { CSSProperties } from 'react'

import { STREET_ORDER, type Street, type StreetIncident } from '@/lib/street'
import type { Service } from '@/types/api'

/** A group of one building, or of none, is as wide as two: its card needs the room. */
const NARROWEST = 2
/** With more buildings' worth of groups than this, the cards need a wider window before they stand side by side. */
const ROOMY = 8

export interface StreetGroup {
  key: string
  /** The incident, or null for the ones that stand still. */
  item: StreetIncident | null
  services: readonly Service[]
  /** The columns its card spans, on a wide window. */
  span: string
}

export interface StreetLayout {
  groups: StreetGroup[]
  /** grid-template-columns, side by side and stacked. */
  wide: string
  stacked: string
  /** Each building's column in the two. */
  columns: Map<Service, { wide: number; stacked: number }>
  tight: boolean
}

export function layOut(street: Street | null): StreetLayout {
  const parts: Pick<StreetGroup, 'key' | 'item' | 'services'>[] =
    street === null || street.crowded || street.open.length === 0
      ? [{ key: 'all', item: null, services: STREET_ORDER }]
      : [
          ...street.open.map((item) => ({ key: item.incident.id, item, services: item.services })),
          ...(street.still.length > 0 ? [{ key: 'still', item: null, services: street.still }] : []),
        ]

  const columns: StreetLayout['columns'] = new Map()
  const wide: string[] = []
  const stacked: string[] = []
  let weight = 0
  const groups = parts.map((part) => {
    if (wide.length > 0) wide.push('28px')
    if (stacked.length > 0 && part.services.length > 0) stacked.push('10px')
    const width = Math.max(part.services.length, NARROWEST)
    const side = (width - part.services.length) / 2
    weight += width
    const first = wide.length + 1
    if (side > 0) wide.push(`minmax(0,${side.toFixed(2)}fr)`)
    for (const service of part.services) {
      wide.push('minmax(0,1fr)')
      stacked.push('minmax(0,1fr)')
      columns.set(service, { wide: wide.length, stacked: stacked.length })
    }
    if (side > 0) wide.push(`minmax(0,${side.toFixed(2)}fr)`)
    return { ...part, span: `${first} / ${wide.length + 1}` }
  })
  return { groups, wide: wide.join(' '), stacked: stacked.join(' '), columns, tight: weight > ROOMY }
}

/** How much later than the first each building starts to shake: uneven, so they are seven buildings and not one. */
const LATE: Record<Service, string> = {
  gateway: '0ms',
  order: '50ms',
  payment: '90ms',
  inventory: '150ms',
  catalog: '190ms',
  auth: '240ms',
  postgres: '280ms',
}

/** A building's own delay, for street.css. Its crack has the same one. */
export const lateVar = (service: Service) => ({ '--late': LATE[service] }) as CSSProperties

/** The columns, for street.css. */
export const gridVars = (layout: StreetLayout) =>
  ({ '--wide': layout.wide, '--stacked': layout.stacked }) as CSSProperties

/** A building's place in them. Its name and its crack have the same one. */
export function columnVars(layout: StreetLayout, service: Service) {
  const at = layout.columns.get(service)
  return { '--at-wide': at?.wide, '--at-stacked': at?.stacked } as CSSProperties
}
