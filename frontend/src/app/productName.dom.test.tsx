// The product is called Hypocenter everywhere a person can see or hear it: the header link, every tab title,
// the rendered pages and index.html. Runs the real routes on the S7 mocks: no request is sent anywhere.
import { render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeAll, describe, expect, it } from 'vitest'

import { Providers } from '@/app/providers'
import { loadRoutesFor, routes } from '@/app/router'
import { s7IncidentId } from '@/mocks/s7'
import indexHtml from '../../index.html?raw'

const PAGES: { path: string; title: string }[] = [
  { path: '/', title: 'Everything’s shaking. Follow the crack' },
  { path: '/inbox', title: 'Inbox' },
  { path: `/incidents/${s7IncidentId}`, title: s7IncidentId },
  { path: '/evaluation', title: 'Evaluation' },
  { path: '/audit', title: 'Audit' },
  { path: '/no-such-page', title: 'Page not found' },
]

const OLD_NAME = /root ?trace/i


const URLS = PAGES.map((p) => p.path)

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
}

/** Everything a person can see or a screen reader can say: text, the tab title and the naming attributes. */
function heardAndSeen(): string {
  const named = [...document.querySelectorAll('[aria-label], [title], [alt], [placeholder], [aria-description]')]
    .flatMap((el) => ['aria-label', 'title', 'alt', 'placeholder', 'aria-description'].map((a) => el.getAttribute(a)))
    .filter(Boolean)
  return [document.title, document.body.textContent ?? '', ...named].join('\n')
}

describe('the header', () => {
  it('has one link to the landing page named Hypocenter, with the logo hidden from screen readers', async () => {
    await open('/inbox')
    const link = await screen.findByRole('link', { name: 'Hypocenter' })
    expect(link.getAttribute('href')).toBe('/')
    const svg = link.querySelector('svg')
    expect(svg).not.toBeNull()
    expect(svg!.getAttribute('aria-hidden')).toBe('true')
  })
})

describe('page titles', () => {
  it.each(PAGES)('$path is titled "$title – Hypocenter"', async ({ path: url, title }) => {
    await open(url)
    await waitFor(() => expect(document.title).toBe(`${title} – Hypocenter`))
  })
})

describe('the old name', () => {
  it.each(PAGES)('appears nowhere on $path, and neither does a bare "RT"', async ({ path: url, title }) => {
    await open(url)
    await waitFor(() => expect(document.title).toBe(`${title} – Hypocenter`))
    await screen.findByRole('heading', { level: 1 })
    const text = heardAndSeen()
    expect(text).not.toMatch(OLD_NAME)
    expect(text).not.toMatch(/\bRT\b/)
  })

  it('appears nowhere a person sees in index.html, which takes the name from brand.ts', () => {
    const html = indexHtml
    // The theme storage key (roottrace-theme) is an identifier, not a name anyone sees: leave it out.
    expect(html.replaceAll('roottrace-theme', '')).not.toMatch(OLD_NAME)
    expect(html).toContain('<title>Everything’s shaking. Follow the crack – %PRODUCT_NAME%</title>')
    expect(html).toContain('<meta name="apple-mobile-web-app-title" content="%PRODUCT_NAME%" />')
    expect(html).toContain('<link rel="icon" type="image/svg+xml" href="/favicon.svg" />')
    expect(html).toContain('<link rel="apple-touch-icon" href="/apple-touch-icon.png" />')
  })
})
