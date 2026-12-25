// Where each page lives: the landing page at /, the Inbox at /inbox, and the links and redirects that lead
// there. Runs the real routes on the S7 mocks: no request is sent anywhere.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeAll, describe, expect, it } from 'vitest'

import { Providers } from '@/app/providers'
import { loadRoutesFor, routes } from '@/app/router'
import { s7IncidentId } from '@/mocks/s7'


const URLS = ['/', '/inbox', '/evaluation', '/audit', '/no-such-page', `/incidents/${s7IncidentId}`]

// Load every page's lazy route before the tests, as the app does for the first URL: a cold import then runs
// in this hook, not inside a test or a findBy's one-second window.
beforeAll(async () => {
  for (const url of URLS) await loadRoutesFor(url)
})

/**
 * Opens `url` the way the app does on a first visit: its lazy routes loaded first, so the page renders inside
 * render() instead of later, inside a findBy's one-second window.
 */
async function open(url: string) {
  await loadRoutesFor(url)
  const router = createMemoryRouter(routes, { initialEntries: [url] })
  render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('routes', () => {
  it('/ is the landing page', async () => {
    await open('/')
    expect(await screen.findByRole('heading', { level: 1, name: 'Everything’s shaking. Follow the crack.' })).toBeTruthy()
  })

  it('/inbox is the Inbox', async () => {
    await open('/inbox')
    expect(await screen.findByRole('heading', { level: 1, name: 'Inbox' })).toBeTruthy()
  })

  it.each(['/incidents', '/incidents/'])('%s redirects to /inbox', async (url) => {
    const router = await open(url)
    await waitFor(() => expect(router.state.location.pathname).toBe('/inbox'))
    expect(await screen.findByRole('heading', { level: 1, name: 'Inbox' })).toBeTruthy()
  })

  it('an unknown address is the 404 page, inside the app', async () => {
    await open('/no-such-page')
    expect(await screen.findByRole('heading', { level: 1, name: 'Page not found' })).toBeTruthy()
  })
})

describe('links into the app', () => {
  it('the app logo goes to the landing page, and the Inbox stays in the menu', async () => {
    await open('/inbox')
    const link = await screen.findByRole('link', { name: 'Hypocenter' })
    expect(link.getAttribute('href')).toBe('/')
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Inbox' }).getAttribute('href')).toBe('/inbox')
  })

  it('the Inbox nav link goes to /inbox and is the current page there', async () => {
    await open('/inbox')
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    const inbox = within(nav).getByRole('link', { name: 'Inbox' })
    expect(inbox.getAttribute('href')).toBe('/inbox')
    expect(inbox.getAttribute('aria-current')).toBe('page')
  })

  it('the Inbox nav link is not current on an incident', async () => {
    await open(`/incidents/${s7IncidentId}`)
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Inbox' }).getAttribute('aria-current')).toBeNull()
  })

  it('"Back to Inbox" on the 404 page goes to /inbox', async () => {
    await open('/no-such-page')
    expect((await screen.findByRole('link', { name: 'Back to Inbox' })).getAttribute('href')).toBe('/inbox')
  })

  it.each([
    ['Inbox', '/inbox', 'Inbox'],
    ['Evaluation', '/evaluation', 'How often is it right?'],
    ['Audit', '/audit', 'The line is unbroken.'],
  ])('the landing page’s menu opens %s without reloading the page', async (name, url, heading) => {
    const router = await open('/')
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Main' })).getByRole('link', { name }))
    await waitFor(() => expect(router.state.location.pathname).toBe(url))
    expect(await screen.findByRole('heading', { level: 1, name: heading })).toBeTruthy()
  })

  it('every "Open the app" on the landing page goes to /inbox, and its logo to /', async () => {
    await open('/')
    const opens = await screen.findAllByRole('link', { name: 'Open the app' })
    expect(opens.length).toBe(2)
    for (const link of opens) expect(link.getAttribute('href')).toBe('/inbox')
    expect(screen.getByRole('link', { name: 'Hypocenter' }).getAttribute('href')).toBe('/')
  })
})
