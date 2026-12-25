// The Inbox street on the page: buildings, cracks, cards and words from the two lists the Inbox reads.
// The rules themselves are in lib/street.test.ts. The API module is mocked: no request is sent anywhere.
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { StreetScene } from '@/components/inbox/StreetScene'
import { AUTO_CLOSE_GRACE_MIN } from '@/lib/alertGrouping'
import { listAlerts, listIncidents } from '@/lib/api'
import { ALERT_LIST_LIMIT, FIRING_LIST_LIMIT, STREET_ORDER } from '@/lib/street'
import { alertAt, incidentOf } from '@/test/inboxFixtures'
import type { Alert, IncidentStatus, IncidentSummary, Service } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listAlerts: vi.fn(),
  listIncidents: vi.fn(),
}))

let n = 0
const alert = (incident: string, service: Service, status: Alert['status'] = 'firing') =>
  alertAt(++n, { incident_id: incident, service, status, ends_at: null })
const incident = (id: string, services: Service[], status: IncidentStatus = 'open', over: Partial<IncidentSummary> = {}) =>
  incidentOf(id, status, `2026-12-${id.slice(-2)}T10:00:00Z`, { services, ...over })

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
}
function scene(qc = client()) {
  const view = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <StreetScene />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { ...view, qc }
}
function serve(incidents: IncidentSummary[], alerts: Alert[]) {
  vi.mocked(listIncidents).mockResolvedValue(incidents)
  vi.mocked(listAlerts).mockResolvedValue(alerts)
}
async function refresh(qc: QueryClient) {
  await act(async () => {
    await qc.refetchQueries()
  })
}

const heading = (name: string) => screen.findByRole('heading', { level: 1, name })
const lean = (container: HTMLElement, service: Service) =>
  container.querySelector<HTMLElement>(`[data-building="${service}"]`)!.style.getPropertyValue('--lean')
/** The services with an open crack, in the layout with the cards side by side. */
const cracks = (container: HTMLElement) =>
  [...container.querySelectorAll('.street-cracks-wide [data-crack][data-open]')].map((c) => c.getAttribute('data-crack'))

beforeEach(() => {
  vi.mocked(listAlerts).mockReset()
  vi.mocked(listIncidents).mockReset()
})

describe('two open incidents', () => {
  beforeEach(() =>
    serve(
      [incident('INC-0019', ['inventory', 'catalog']), incident('INC-0011', ['gateway', 'payment'], 'diagnosed')],
      [alert('INC-0019', 'inventory'), alert('INC-0019', 'catalog'), alert('INC-0011', 'gateway'), alert('INC-0011', 'payment')],
    ),
  )

  it('says it in words, with the investigation finished only for the diagnosed one', async () => {
    scene()
    await heading('4 of 7 parts are shaking.')
    expect(screen.getByText('2 open incidents. One investigation has finished.')).toBeTruthy()
    expect(document.title).toMatch(/^Inbox/)
  })

  it('tells a screen reader which buildings shake', async () => {
    scene()
    await heading('4 of 7 parts are shaking.')
    const row = screen.getByRole('list', { name: 'The parts of the shop' })
    expect(within(row).getAllByRole('img').map((b) => b.getAttribute('aria-label'))).toEqual([
      'gateway, shaking',
      'order, standing still',
      'payment, shaking',
      'inventory, shaking',
      'catalog, shaking',
      'auth, standing still',
      'postgres, standing still',
    ])
  })

  it('leans what shakes, gives it an alarm sign and leads a crack from it', async () => {
    const { container } = scene()
    await heading('4 of 7 parts are shaking.')
    expect(lean(container, 'gateway')).not.toBe('0deg')
    expect(lean(container, 'auth')).toBe('0deg')
    // A sign as well as a colour.
    expect(container.querySelectorAll('[data-alarm]')).toHaveLength(4)
    expect(cracks(container)).toEqual(['gateway', 'payment', 'inventory', 'catalog'])
  })

  it('has a card for each, with its services in words and a link, the one with an answer first', async () => {
    scene()
    await heading('4 of 7 parts are shaking.')
    const links = screen.getAllByRole('link')
    expect(links.map((l) => [l.textContent, l.getAttribute('href')])).toEqual([
      ['See the result for INC-0011', '/incidents/INC-0011'],
      ['Open the incident for INC-0019', '/incidents/INC-0019'],
    ])
    expect(screen.getByText('gateway and payment')).toBeTruthy()
    expect(screen.getByRole('heading', { level: 2, name: 'Standing still' })).toBeTruthy()
    expect(screen.getByText('order, auth or postgres')).toBeTruthy()
  })

  it('names no cause: the list has none', async () => {
    const { container } = scene()
    await heading('4 of 7 parts are shaking.')
    expect(container.textContent).not.toMatch(/cause|because|fixed|verified/i)
  })
})

describe('the alerts end while the incident is open', () => {
  const inc = incident('INC-0011', ['order', 'payment'])
  const stoppedLine = `The alerts have stopped. It closes by itself after ${AUTO_CLOSE_GRACE_MIN} quiet minutes.`

  it('straightens one building at a time, where it stands, and the card stays', async () => {
    serve([inc], [alert('INC-0011', 'order'), alert('INC-0011', 'payment')])
    const { container, qc } = scene()
    await heading('2 of 7 parts are shaking.')
    const order = container.querySelector('[data-building="order"]')
    const crack = container.querySelector('.street-cracks-wide [data-crack="order"]')
    expect(screen.queryByText(stoppedLine)).toBeNull()

    serve([inc], [alert('INC-0011', 'order', 'resolved'), alert('INC-0011', 'payment')])
    await refresh(qc)
    await heading('1 of 7 parts is shaking.')
    expect(cracks(container)).toEqual(['payment'])
    expect(screen.queryByText(stoppedLine)).toBeNull()

    serve([inc], [alert('INC-0011', 'order', 'resolved'), alert('INC-0011', 'payment', 'resolved')])
    await refresh(qc)
    await heading('Everything is standing still.')
    expect(cracks(container)).toEqual([])
    expect(STREET_ORDER.map((s) => lean(container, s))).toEqual(Array(7).fill('0deg'))
    expect(container.querySelector('[data-alarm]')).toBeNull()
    expect(screen.getByText(stoppedLine)).toBeTruthy()
    expect(screen.getByRole('link', { name: /INC-0011/ })).toBeTruthy()
    expect(container.textContent).not.toMatch(/fixed|verified|resolved/i)
    // The same elements, so the change can be smooth instead of the street being drawn again.
    expect(container.querySelector('[data-building="order"]')).toBe(order)
    expect(container.querySelector('.street-cracks-wide [data-crack="order"]')).toBe(crack)

    serve([{ ...inc, status: 'resolved' }], [alert('INC-0011', 'order', 'resolved')])
    await refresh(qc)
    expect(await screen.findByText('No open incidents.')).toBeTruthy()
    expect(screen.queryByText(stoppedLine)).toBeNull()
    expect(screen.queryByRole('link')).toBeNull()
    expect(container.querySelector('[data-building="order"]')).toBe(order)
  })
})

describe('how many are open', () => {
  const some = (['gateway', 'order', 'auth', 'catalog'] as const).map((s, i) => incident(`INC-001${i}`, [s]))
  const alerts = () => some.map((i) => alert(i.id, i.services[0]))

  it('none: all seven stand still, with nothing under the ground', async () => {
    serve([incident('INC-0011', ['order'], 'resolved')], [])
    scene()
    await heading('Everything is standing still.')
    expect(screen.getByText('No open incidents.')).toBeTruthy()
    expect(screen.queryByRole('region', { name: 'Open incidents' })).toBeNull()
    expect(screen.getAllByRole('img', { name: /standing still$/ })).toHaveLength(7)
  })

  it('three: a card each, with cracks', async () => {
    serve(some.slice(0, 3), alerts())
    const { container } = scene()
    await heading('3 of 7 parts are shaking.')
    expect(screen.getAllByRole('link')).toHaveLength(3)
    expect(cracks(container)).toHaveLength(3)
  })

  it('four: a plain grid of cards, without cracks', async () => {
    serve(some, alerts())
    const { container } = scene()
    await heading('4 of 7 parts are shaking.')
    const under = screen.getByRole('region', { name: 'Open incidents' })
    expect(within(under).getAllByRole('listitem')).toHaveLength(4)
    expect(within(under).getAllByRole('link')).toHaveLength(4)
    expect(container.querySelector('[data-crack]')).toBeNull()
  })

  it('two that share a service: both cards, and one crack from the shared building', async () => {
    serve(
      [incident('INC-0011', ['payment']), incident('INC-0012', ['payment'])],
      [alert('INC-0011', 'payment'), alert('INC-0012', 'payment')],
    )
    const { container } = scene()
    await heading('1 of 7 parts is shaking.')
    expect(screen.getAllByRole('link')).toHaveLength(2)
    expect(cracks(container)).toEqual(['payment'])
  })
})

describe('shaking once', () => {
  const shakes = (container: HTMLElement) => container.querySelectorAll('.street-shake').length

  it('shakes when its incident first appears, and not again on coming back to the Inbox', async () => {
    serve([incident('INC-0701', ['order'])], [alert('INC-0701', 'order')])
    const first = scene()
    await heading('1 of 7 parts is shaking.')
    expect(shakes(first.container)).toBe(1)
    first.unmount()

    const second = scene()
    await heading('1 of 7 parts is shaking.')
    expect(shakes(second.container)).toBe(0)
    expect(lean(second.container, 'order')).not.toBe('0deg')

    // A new incident on another building shakes that one only.
    serve([incident('INC-0701', ['order']), incident('INC-0702', ['auth'])], [alert('INC-0701', 'order'), alert('INC-0702', 'auth')])
    await refresh(second.qc)
    await heading('2 of 7 parts are shaking.')
    expect(second.container.querySelector('[data-building="auth"] .street-shake')).toBeTruthy()
    expect(shakes(second.container)).toBe(1)
  })
})

describe('the first look at a shaking street', () => {
  const late = (el: Element) => (el as HTMLElement).style.getPropertyValue('--late')

  it('shakes each building a little later than the next, and opens its crack with it, once', async () => {
    serve(
      [incident('INC-0801', ['gateway', 'order', 'payment'])],
      [alert('INC-0801', 'gateway'), alert('INC-0801', 'order'), alert('INC-0801', 'payment')],
    )
    const first = scene()
    await heading('3 of 7 parts are shaking.')
    const delays = [...first.container.querySelectorAll('.street-shake')].map(late)
    expect(delays).toEqual(['0ms', '50ms', '90ms'])
    const opening = [...first.container.querySelectorAll('.street-cracks-wide [data-first]')]
    expect(opening.map((c) => [c.getAttribute('data-crack'), late(c)])).toEqual([
      ['gateway', '0ms'],
      ['order', '50ms'],
      ['payment', '90ms'],
    ])
    first.unmount()

    const second = scene()
    await heading('3 of 7 parts are shaking.')
    expect(cracks(second.container)).toHaveLength(3)
    expect(second.container.querySelector('[data-first]')).toBeNull()
  })

  it('keeps room for the cards while the lists load, and brings them in only then', async () => {
    serve([incident('INC-0802', ['auth'])], [alert('INC-0802', 'auth')])
    const { container, qc, unmount } = scene()
    expect(container.querySelector('[data-street-room]')).toBeTruthy()
    await heading('1 of 7 parts is shaking.')
    expect(container.querySelector('[data-street-room]')).toBeNull()
    expect(container.querySelector('.street-arrives .street-card')).toBeTruthy()
    unmount()

    // Coming back, the lists are there already: nothing arrives.
    const back = scene(qc)
    expect(back.container.querySelector('[data-street-room]')).toBeNull()
    expect(back.container.querySelector('.street-card')).toBeTruthy()
    expect(back.container.querySelector('.street-arrives')).toBeNull()
  })
})

describe('loading, errors and old data', () => {
  it('claims nothing while the lists load, not even with one of them in', async () => {
    vi.mocked(listIncidents).mockResolvedValue([])
    vi.mocked(listAlerts).mockReturnValue(new Promise(() => {}))
    scene()
    expect(await screen.findByText('Loading incidents…')).toBeTruthy()
    expect(screen.queryByText(/standing still|shaking/i)).toBeNull()
    expect(screen.queryAllByRole('img')).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Add alert' })).toBeTruthy()
  })

  it('says when the incidents could not be loaded, and tries again', async () => {
    vi.mocked(listIncidents).mockRejectedValueOnce(new Error('GET /incidents failed: 500'))
    vi.mocked(listAlerts).mockResolvedValue([])
    scene()
    expect((await screen.findByRole('alert')).textContent).toContain('GET /incidents failed: 500')
    expect(screen.queryByText(/standing still|shaking/i)).toBeNull()
    vi.mocked(listIncidents).mockResolvedValue([])
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await heading('Everything is standing still.')
  })

  it('shows the open incidents when only the alerts fail, and says it does not know what shakes', async () => {
    vi.mocked(listIncidents).mockResolvedValue([incident('INC-0011', ['order'])])
    vi.mocked(listAlerts).mockRejectedValue(new Error('no'))
    scene()
    await heading('1 open incident.')
    expect(screen.getByText('Which parts are shaking isn’t known right now.')).toBeTruthy()
    expect(screen.getByRole('img', { name: 'order, not known' })).toBeTruthy()
    expect(screen.getByRole('img', { name: 'auth, standing still' })).toBeTruthy()
    expect(screen.queryByText(/The alerts have stopped/)).toBeNull()
  })

  it.each([
    ['incidents', listIncidents],
    ['alerts', listAlerts],
  ])('keeps the street and says so when a refresh of the %s fails', async (what, call) => {
    serve([incident('INC-0011', ['order'])], [alert('INC-0011', 'order')])
    const { qc } = scene()
    await heading('1 of 7 parts is shaking.')
    vi.mocked(call).mockRejectedValue(new TypeError('Failed to fetch'))
    await refresh(qc)
    expect(await screen.findByText(new RegExp(`couldn't refresh the ${what}`, 'i'))).toBeTruthy()
    expect(screen.getByRole('heading', { level: 1, name: '1 of 7 parts is shaking.' })).toBeTruthy()
  })
})

describe('an alert list cut off at its limit', () => {
  const inc = incident('INC-0011', ['payment'])
  const page = Array.from({ length: ALERT_LIST_LIMIT }, (_, i) => alertAt(1000 + i, { id: `p${i}`, incident_id: null }))

  it('asks for the firing alerts on their own, so one that has fired for long still shakes its building', async () => {
    vi.mocked(listIncidents).mockResolvedValue([inc])
    vi.mocked(listAlerts).mockImplementation(async (params) =>
      params?.status === 'firing' ? [alert('INC-0011', 'payment')] : page,
    )
    scene()
    await heading('1 of 7 parts is shaking.')
    expect(listAlerts).toHaveBeenCalledWith({ status: 'firing', limit: FIRING_LIST_LIMIT })
  })

  it('does not ask while the list is short', async () => {
    serve([inc], [alert('INC-0011', 'payment')])
    scene()
    await heading('1 of 7 parts is shaking.')
    expect(vi.mocked(listAlerts).mock.calls.filter(([p]) => p?.status === 'firing')).toHaveLength(0)
  })
})
