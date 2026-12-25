// The record cards of "How do we know?": each opens in place and shows its stored record with the backend off;
// opening one asks the backend once, and only a 200 with this very incident adds the link to the app.
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Records } from '@/components/landing/Records'
import { INC30 } from '@/landing/inc0030'

const config = vi.hoisted(() => ({ API_BASE_URL: '', USE_MOCKS: false }))
vi.mock('@/lib/config', () => config)

const incident = { id: 'INC-0030', first_alert_at: INC30.incident.firstAlertAt.value }
const answer = (status: number, body: unknown) => () => Promise.resolve(new Response(JSON.stringify(body), { status }))
const backendOff = () => Promise.reject(new TypeError('Failed to fetch: the backend is off'))
const fetchSpy = vi.fn<typeof fetch>()

beforeEach(() => {
  config.USE_MOCKS = false
  fetchSpy.mockReset().mockImplementation(backendOff)
  vi.stubGlobal('fetch', fetchSpy)
})
afterEach(() => vi.unstubAllGlobals())

const setup = () =>
  render(
    <MemoryRouter>
      <Records />
    </MemoryRouter>,
  )
const card = (name: RegExp) => screen.getByRole('button', { name })
const open = async (name: RegExp) => {
  await userEvent.click(card(name))
  await act(async () => {}) // the backend's answer
  return document.getElementById(card(name).getAttribute('aria-controls')!)!
}
const appLink = () => screen.queryByRole('link', { name: 'Open it in the app' })

describe('a record card', () => {
  it.each([
    [/^Update history/, 'E-C-001', '24 Dec 2026, 18:05:34 IST', [INC30.change.text.value]],
    [
      /^Error log/,
      'E-L-003',
      '24 Dec 2026, 18:06:07 – 18:07:18 IST',
      ["New template 'Charge failed: rounding error for currency USD'", 'count_window: 177', 'count_prior_window: 0'],
    ],
    [
      /^Side-by-side check/,
      'E-V-001',
      '24 Dec 2026, 17:20:00 – 18:07:20 IST',
      [INC30.versionSplit.text.value, '1.4.0: requests 9958, ratio_5xx 0', '1.5.0: requests 262, ratio_5xx 0.6533'],
    ],
  ])('%s opens %s in place with the backend off', async (name, id, time, stored) => {
    setup()
    expect(card(name).getAttribute('aria-expanded')).toBe('false')
    expect(document.getElementById(card(name).getAttribute('aria-controls')!)!.hidden).toBe(true)

    const body = await open(name)
    expect(card(name).getAttribute('aria-expanded')).toBe('true')
    expect(body.hidden).toBe(false)
    const facts = [...body.querySelectorAll('dl > div')].map((row) => [...row.children].map((c) => c.textContent))
    expect(facts).toEqual([['Evidence', id], ['Incident', 'INC-0030'], ['Time', time], ['Service', 'payment']])
    expect([...body.querySelectorAll('.land-record-stored p')].map((p) => p.textContent)).toEqual(stored)
    expect(appLink()).toBeNull()

    await userEvent.click(card(name))
    expect(body.hidden).toBe(true)
  })

  it('sends nothing until a card is opened, then one GET for the incident', async () => {
    fetchSpy.mockImplementation(answer(200, { incident }))
    setup()
    expect(fetchSpy).not.toHaveBeenCalled()
    await open(/^Error log/)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    const [url, init] = fetchSpy.mock.calls[0]
    expect(url).toBe('/api/incidents/INC-0030')
    expect(init?.method ?? 'GET').toBe('GET')
    // Closing it asks nothing, and neither does opening it again once the answer was yes.
    await userEvent.click(card(/^Error log/))
    await open(/^Error log/)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
  })

  it('links to its evidence in the app after a 200, only in the card that was opened', async () => {
    fetchSpy.mockImplementation(answer(200, { incident }))
    setup()
    const body = await open(/^Side-by-side check/)
    expect(screen.getAllByRole('link')).toHaveLength(1)
    expect(within(body).getByRole('link', { name: 'Open it in the app' }).getAttribute('href')).toBe('/incidents/INC-0030?ev=E-V-001')
  })

  it('shows no link before the answer is there', async () => {
    let reply: (response: Response) => void = () => {}
    fetchSpy.mockImplementation(() => new Promise((resolve) => (reply = resolve)))
    setup()
    await open(/^Error log/)
    expect(appLink()).toBeNull()
    await act(async () => reply(new Response(JSON.stringify({ incident }))))
    expect(appLink()).toBeTruthy()
  })

  it.each([
    ['404, a database without it', answer(404, { error: { message: 'not found' } })],
    ['500, the proxy with the backend off', answer(500, null)],
    ['203, not a 200', answer(203, { incident })],
    ['200 with a web page', () => Promise.resolve(new Response('<!doctype html>', { status: 200 }))],
    ['200 with another machine’s own INC-0030', answer(200, { incident: { ...incident, first_alert_at: '2026-11-02T08:00:00Z' } })],
    ['no answer at all', backendOff],
  ])('shows no link after %s', async (_, reply) => {
    fetchSpy.mockImplementation(reply)
    setup()
    const body = await open(/^Update history/)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(appLink()).toBeNull()
    expect(body.textContent).toContain('E-C-001') // the record is there all the same
  })

  it('asks nothing on mock data, where the app would not find the incident', async () => {
    config.USE_MOCKS = true
    fetchSpy.mockImplementation(answer(200, { incident }))
    setup()
    const body = await open(/^Update history/)
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(appLink()).toBeNull()
    expect(body.textContent).toContain('E-C-001')
  })
})
