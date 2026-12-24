/**
 * What the Inbox street shows (DESIGN.md, The street). A service shakes only while an unresolved incident names
 * it and it still has a firing alert in that incident: an incident stays open for a while after its alerts end,
 * so its status alone would keep the street shaking after the trouble has stopped.
 */
import { isActiveIncident } from '@/lib/statusStyles'
import { plural } from '@/lib/words'
import type { Alert, IncidentSummary, Service } from '@/types/api'

/** The buildings, left to right. */
export const STREET_ORDER: readonly Service[] = [
  'gateway',
  'order',
  'payment',
  'inventory',
  'catalog',
  'auth',
  'postgres',
]

/** With more open incidents than this the cards are a plain grid, without cracks. */
const MOST_ON_THE_STREET = 3

/** GET /api/alerts returns this many alerts unless asked for more (backend/app/api/alerts.py), and 500 at most. */
export const ALERT_LIST_LIMIT = 100
export const FIRING_LIST_LIMIT = 500

export interface KnownAlerts {
  alerts: readonly Alert[]
  /** No firing alert can be missing from `alerts`. */
  complete: boolean
}

/**
 * The Inbox's alert list, plus the firing alerts asked for on their own. The list holds the newest 100, so on a
 * busy system an alert that has been firing for long can have dropped off its end; the second list has it.
 */
export function knownAlerts(list: readonly Alert[] | undefined, firing: readonly Alert[] | undefined): KnownAlerts {
  if (!list) return { alerts: [], complete: false }
  if (list.length < ALERT_LIST_LIMIT) return { alerts: list, complete: true }
  // An alert in both is read from the main list: that one shows it ending.
  const listed = new Set(list.map((alert) => alert.id))
  return {
    alerts: [...list, ...(firing ?? []).filter((alert) => !listed.has(alert.id))],
    complete: firing !== undefined && firing.length < FIRING_LIST_LIMIT,
  }
}

export interface StreetIncident {
  incident: IncidentSummary
  /** The buildings that stand over this incident's card. Empty when newer incidents have them all. */
  services: Service[]
  /** Those of them that shake, each with a crack down to the card. */
  shaking: Service[]
  /** None of its alerts is firing any more. Never "fixed": the API does not say so. */
  stopped: boolean
}

export interface Street {
  /** The unresolved incidents: those with an answer first, then newest first. */
  open: StreetIncident[]
  shaking: Service[]
  /** Services no open incident names. */
  still: Service[]
  crowded: boolean
  /** False when a firing alert may be missing, so the words claim less. */
  sure: boolean
}

export function buildStreet(incidents: readonly IncidentSummary[], { alerts, complete }: KnownAlerts): Street {
  const newestFirst = incidents
    .filter((incident) => isActiveIncident(incident.status))
    .sort((a, b) => Date.parse(b.opened_at) - Date.parse(a.opened_at))
  const oldestAlertMs = Math.min(...alerts.map((alert) => Date.parse(alert.started_at)))
  const cutOff = alerts.length >= ALERT_LIST_LIMIT

  const facts = newestFirst.map((incident) => {
    const own = alerts.filter((alert) => alert.incident_id === incident.id)
    const firing = own.filter((alert) => alert.status === 'firing')
    return {
      incident,
      firing: new Set(firing.map((alert) => alert.service)),
      anyFiring: firing.length > 0,
      // The two lists are read one after the other: an incident that has just opened can be here before its alerts.
      unread: own.length === 0 && (!cutOff || Date.parse(incident.opened_at) >= oldestAlertMs),
    }
  })
  const sure = facts.length === 0 || (complete && !facts.some((fact) => fact.unread))

  /** Each building stands over the newest incident its service fires in, else the newest one that names it. */
  const over = new Map<Service, { id: string; shakes: boolean }>()
  for (const service of STREET_ORDER) {
    const naming = facts.filter(({ incident }) => incident.services.includes(service))
    const fires = naming.find(({ firing }) => firing.has(service))
    const home = fires ?? naming[0]
    if (home) over.set(service, { id: home.incident.id, shakes: fires !== undefined })
  }

  const open = facts.map(({ incident, anyFiring, unread }) => {
    const services = STREET_ORDER.filter((service) => over.get(service)?.id === incident.id)
    return {
      incident,
      services,
      shaking: services.filter((service) => over.get(service)?.shakes),
      stopped: complete && !unread && !anyFiring,
    }
  })
  const answerFirst = (item: StreetIncident) => (item.incident.status === 'diagnosed' ? 0 : 1)

  return {
    open: open.sort((a, b) => answerFirst(a) - answerFirst(b)),
    shaking: STREET_ORDER.filter((service) => over.get(service)?.shakes),
    still: STREET_ORDER.filter((service) => !over.has(service)),
    crowded: open.length > MOST_ON_THE_STREET,
    sure,
  }
}

const openCount = (street: Street) => `${plural(street.open.length, 'open incident')}.`

/** The page's heading. */
export function streetHeading(street: Street): string {
  const total = STREET_ORDER.length
  const shaking = street.shaking.length
  if (shaking === 0) return street.sure ? 'Everything is standing still.' : openCount(street)
  if (shaking === total) return `All ${total} parts are shaking.`
  const count = `${shaking} of ${total} parts ${shaking === 1 ? 'is' : 'are'} shaking.`
  return street.sure ? count : `At least ${count}`
}

const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine']
const word = (count: number) => WORDS[count] ?? String(count)

function answerPart(street: Street): string | null {
  const ready = street.open.filter(({ incident }) => incident.status === 'diagnosed').length
  if (ready === 0) return null
  const total = street.open.length
  const who = total === 1 ? 'It' : ready < total ? word(ready) : total === 2 ? 'Both' : 'All'
  return `${who} ${total === 1 || ready === 1 ? 'has' : 'have'} an answer ready for you to check.`
}

function stoppedPart(street: Street): string | null {
  const stopped = street.open.filter((item) => item.stopped).length
  if (stopped === 0) return null
  const total = street.open.length
  if (total === 1) return 'Its alerts have stopped.'
  if (stopped === total) return 'All their alerts have stopped.'
  return `The alerts of ${word(stopped).toLowerCase()} have stopped.`
}

/** The sentence under the heading. It names no cause: the list API has none. */
export function streetSentence(street: Street): string {
  if (street.open.length === 0) return 'No open incidents.'
  const first =
    !street.sure && street.shaking.length === 0 ? 'Which parts are shaking isn’t known right now.' : openCount(street)
  return [first, answerPart(street), stoppedPart(street)].filter(Boolean).join(' ')
}
