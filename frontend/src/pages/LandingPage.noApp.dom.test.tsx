// The landing page stands on its own: it renders with the backend switched off, sends no request, and loads
// none of the app's code. Every app module it must not touch throws on import here, so a stray import fails.
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { loadRoutesFor, routes } from '@/app/router'

vi.mock('@/lib/api', () => {
  throw new Error('the landing page loaded the API client')
})
vi.mock('@/lib/queries', () => {
  throw new Error('the landing page loaded the app queries')
})
vi.mock('@/mocks/store', () => {
  throw new Error('the landing page loaded the mock store')
})
vi.mock('@/components/layout/AppShell', () => {
  throw new Error('the landing page loaded the app shell')
})
vi.mock('@/app/appPages', () => {
  throw new Error('the landing page loaded the app pages')
})
vi.mock('@tanstack/react-query', () => {
  throw new Error('the landing page loaded React Query')
})

// As the app does on a first visit: the page's lazy route is loaded first (the mocks above still throw for
// anything it imports), here rather than in the test, so the page renders inside render(), not later
// inside findBy's one-second window.
beforeAll(() => loadRoutesFor('/'))

const fetchSpy = vi.fn(() => Promise.reject(new TypeError('Failed to fetch: the backend is off')))
const eventSourceSpy = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchSpy)
  vi.stubGlobal('EventSource', eventSourceSpy)
})
afterEach(() => {
  vi.unstubAllGlobals()
  fetchSpy.mockClear()
  eventSourceSpy.mockClear()
})

describe('the landing page without the backend', () => {
  it('renders every section and sends no request', async () => {
    const router = createMemoryRouter(routes, { initialEntries: ['/'] })
    render(
      <Providers>
        <RouterProvider router={router} />
      </Providers>,
    )
    expect(await screen.findByRole('heading', { level: 1, name: 'Find where it started.' })).toBeTruthy()
    for (const name of [
      'The name',
      'A real run: INC-0017',
      'How it works',
      'Results',
      'What it won’t do',
      'Honest limits',
    ]) {
      expect(screen.getByRole('heading', { level: 2, name })).toBeTruthy()
    }
    expect(screen.getByText('60.87%')).toBeTruthy()
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(eventSourceSpy).not.toHaveBeenCalled()
  })
})
