// What the Inbox street shows: which services shake, over which incident each building stands, and the words.
import { describe, expect, it } from 'vitest'

import { ALERT_LIST_LIMIT, buildStreet, knownAlerts, streetHeading, streetSentence, STREET_ORDER } from '@/lib/street'
import { alertAt, incidentOf } from '@/test/inboxFixtures'
import type { Alert, IncidentSummary, Service } from '@/types/api'
import { SERVICES } from '@/types/domain'

let n = 0
const firing = (incident: string | null, service: Service, over: Partial<Alert> = {}) =>
  alertAt(++n, { incident_id: incident, service, status: 'firing', ends_at: null, ...over })
const ended = (incident: string | null, service: Service) => alertAt(++n, { incident_id: incident, service, status: 'resolved' })
const open = (id: string, services: Service[], over: Partial<IncidentSummary> = {}) =>
  incidentOf(id, 'open', `2026-12-${id.slice(-2)}T10:00:00Z`, { services, ...over })

const street = (incidents: IncidentSummary[], alerts: Alert[]) =>
  buildStreet(incidents, knownAlerts(alerts, undefined))
const words = (s: ReturnType<typeof buildStreet>) => `${streetHeading(s)} ${streetSentence(s)}`

it('has every service once, always in the same order', () => {
  expect([...STREET_ORDER].sort()).toEqual([...SERVICES].sort())
})

describe('what shakes', () => {
  it('all alerts firing: every service of the incident shakes, the others stand still', () => {
    const s = street(
      [open('INC-0011', ['payment', 'order', 'gateway'])],
      [firing('INC-0011', 'payment'), firing('INC-0011', 'order'), firing('INC-0011', 'gateway')],
    )
    expect(s.shaking).toEqual(['gateway', 'order', 'payment'])
    expect(s.open[0]).toMatchObject({ services: ['gateway', 'order', 'payment'], shaking: ['gateway', 'order', 'payment'], stopped: false })
    expect(s.still).toEqual(['inventory', 'catalog', 'auth', 'postgres'])
    expect(streetHeading(s)).toBe('3 of 7 parts are shaking.')
  })

  it('some alerts ended: only the services that still have a firing one shake', () => {
    const s = street(
      [open('INC-0011', ['payment', 'order'])],
      [ended('INC-0011', 'payment'), ended('INC-0011', 'order'), firing('INC-0011', 'order')],
    )
    expect(s.shaking).toEqual(['order'])
    expect(s.open[0]).toMatchObject({ services: ['order', 'payment'], shaking: ['order'], stopped: false })
    expect(words(s)).toBe('1 of 7 parts is shaking. 1 open incident.')
  })

  it('all alerts ended while the incident is open: everything stands still and the card stays', () => {
    const s = street([open('INC-0011', ['payment', 'order'])], [ended('INC-0011', 'payment'), ended('INC-0011', 'order')])
    expect(s.shaking).toEqual([])
    expect(s.open).toHaveLength(1)
    expect(s.open[0]).toMatchObject({ services: ['order', 'payment'], shaking: [], stopped: true })
    expect(words(s)).toBe('Everything is standing still. 1 open incident. Its alerts have stopped.')
  })

  it('resolved: nothing shakes and there is no card, even with an alert still marked firing', () => {
    const s = street([incidentOf('INC-0011', 'resolved', '2026-12-11T10:00:00Z')], [firing('INC-0011', 'payment')])
    expect(s).toMatchObject({ shaking: [], open: [], sure: true })
    expect(words(s)).toBe('Everything is standing still. No open incidents.')
  })

  it('needs both: a firing alert of another incident, or of a service the incident does not name, moves nothing', () => {
    const s = street(
      [open('INC-0011', ['payment']), incidentOf('INC-0010', 'resolved', '2026-12-10T10:00:00Z')],
      [ended('INC-0011', 'payment'), firing('INC-0010', 'payment'), firing(null, 'payment'), firing('INC-0011', 'auth')],
    )
    expect(s.shaking).toEqual([])
  })
})

describe('how many incidents are open', () => {
  it('none', () => expect(words(street([], []))).toBe('Everything is standing still. No open incidents.'))

  it('two, the one whose investigation is finished first', () => {
    const s = street(
      [open('INC-0019', ['inventory', 'catalog']), open('INC-0011', ['gateway', 'order', 'payment'], { status: 'diagnosed' })],
      [firing('INC-0019', 'inventory'), firing('INC-0019', 'catalog'), ...(['gateway', 'order', 'payment'] as const).map((x) => firing('INC-0011', x))],
    )
    expect(s.open.map((o) => o.incident.id)).toEqual(['INC-0011', 'INC-0019'])
    expect(s.crowded).toBe(false)
    expect(words(s)).toBe('5 of 7 parts are shaking. 2 open incidents. One investigation has finished.')
  })

  it('three: a street; four: a grid', () => {
    const many = (['gateway', 'order', 'auth', 'catalog'] as const).map((x, i) => open(`INC-001${i}`, [x]))
    const alerts = many.map((i) => firing(i.id, i.services[0]))
    expect(street(many.slice(0, 3), alerts)).toMatchObject({ crowded: false, shaking: ['gateway', 'order', 'auth'] })
    const four = street(many, alerts)
    expect(four.crowded).toBe(true)
    expect(four.open).toHaveLength(4)
    expect(words(four)).toBe('4 of 7 parts are shaking. 4 open incidents.')
  })

  it('every service', () => {
    const s = street([open('INC-0011', [...SERVICES])], SERVICES.map((x) => firing('INC-0011', x)))
    expect(streetHeading(s)).toBe('All 7 parts are shaking.')
    expect(s.still).toEqual([])
  })
})

describe('two open incidents share a service', () => {
  const older = open('INC-0011', ['payment', 'order'], { opened_at: '2026-12-01T00:00:00Z' })
  const newer = open('INC-0012', ['payment'], { opened_at: '2026-12-02T00:00:00Z' })
  const groups = (s: ReturnType<typeof buildStreet>) => Object.fromEntries(s.open.map((o) => [o.incident.id, o.services]))

  it('the building stands over the newest, whatever order the server sent, and both cards show', () => {
    for (const list of [[older, newer], [newer, older]]) {
      const s = street(list, [firing('INC-0011', 'payment'), firing('INC-0011', 'order'), firing('INC-0012', 'payment')])
      expect(groups(s)).toEqual({ 'INC-0012': ['payment'], 'INC-0011': ['order'] })
      expect(s.shaking).toEqual(['order', 'payment'])
    }
  })

  it('an incident can keep its card with no building left over it', () => {
    const s = street([newer, open('INC-0010', ['payment'])], [firing('INC-0010', 'payment'), firing('INC-0012', 'payment')])
    expect(groups(s)).toEqual({ 'INC-0010': ['payment'], 'INC-0012': [] })
  })

  it('goes to the older one while only that one still fires, so the crack leads to the right card', () => {
    const s = street([newer, older], [ended('INC-0012', 'payment'), firing('INC-0011', 'payment'), ended('INC-0011', 'order')])
    expect(groups(s)).toEqual({ 'INC-0012': [], 'INC-0011': ['order', 'payment'] })
    expect(s.open.find((o) => o.incident.id === 'INC-0012')?.stopped).toBe(true)
  })
})

describe('the sentence', () => {
  const say = (...statuses: IncidentSummary['status'][]) => {
    const list = statuses.map((status, i) => open(`INC-001${i}`, [SERVICES[i]], { status }))
    return streetSentence(street(list, list.map((i) => firing(i.id, i.services[0]))))
  }
  it('says an investigation is finished only for diagnosed incidents, and never promises an answer', () => {
    expect(say('diagnosed')).toBe('1 open incident. One investigation has finished.')
    expect(say('diagnosed', 'diagnosed')).toBe('2 open incidents. Two investigations have finished.')
    expect(say('diagnosed', 'diagnosed', 'open')).toBe('3 open incidents. Two investigations have finished.')
    expect(say('diagnosed', 'diagnosed', 'diagnosed')).toBe('3 open incidents. Three investigations have finished.')
    expect(say('open', 'investigating', 'mitigating')).toBe('3 open incidents.')
  })
  it('says how many have gone quiet', () => {
    const list = [open('INC-0011', ['payment']), open('INC-0012', ['order']), open('INC-0013', ['auth'])]
    const quiet = [ended('INC-0011', 'payment'), ended('INC-0012', 'order')]
    expect(streetSentence(street(list, [...quiet, firing('INC-0013', 'auth')]))).toBe('3 open incidents. The alerts of two have stopped.')
    expect(streetSentence(street(list, [...quiet, ended('INC-0013', 'auth')]))).toBe('3 open incidents. All their alerts have stopped.')
  })
})

describe('when the alerts are not all known', () => {
  const inc = open('INC-0011', ['payment', 'order'])
  /** A full page of newer alerts that belong to other incidents. */
  const page = Array.from({ length: ALERT_LIST_LIMIT }, (_, i) => alertAt(1000 + i, { id: `p${i}` }))

  it('a full list may be cut off, so the firing alerts asked for on their own fill it in', () => {
    const old = firing('INC-0011', 'payment')
    const s = buildStreet([inc], knownAlerts(page, [old]))
    expect(s).toMatchObject({ shaking: ['payment'], sure: true })
  })

  it('a full list without them makes no claim', () => {
    const s = buildStreet([inc], knownAlerts(page, undefined))
    expect(s.sure).toBe(false)
    expect(s.open[0].stopped).toBe(false)
    expect(words(s)).toBe('1 open incident. Which parts are shaking isn’t known right now.')
    const some = buildStreet([inc], knownAlerts([firing('INC-0011', 'order'), ...page.slice(1)], undefined))
    expect(streetHeading(some)).toBe('At least 1 of 7 parts is shaking.')
  })

  it('the main list wins over the firing one for an alert in both: it may have ended in between', () => {
    const a = firing('INC-0011', 'payment')
    const s = buildStreet([inc], knownAlerts([{ ...a, status: 'resolved' }, ...page.slice(1)], [a]))
    expect(s).toMatchObject({ shaking: [], sure: true })
    expect(s.open[0].stopped).toBe(true)
  })

  it('no alerts at all (they did not load): no claim either way', () => {
    const s = buildStreet([inc], knownAlerts(undefined, undefined))
    expect(words(s)).toBe('1 open incident. Which parts are shaking isn’t known right now.')
    expect(s.open[0].stopped).toBe(false)
    expect(streetHeading(buildStreet([], knownAlerts(undefined, undefined)))).toBe('Everything is standing still.')
  })

  it('an incident that has just opened, before its alerts are read, has not "stopped"', () => {
    const s = street([open('INC-0011', ['payment'], { opened_at: new Date().toISOString() })], [alertAt(1, { incident_id: null })])
    expect(s.open[0].stopped).toBe(false)
    expect(streetHeading(s)).toBe('1 open incident.')
  })
})
