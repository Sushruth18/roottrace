// The drawer as an overlay below the header (DESIGN.md, Evidence drawer): the header stays reachable,
// a full-width drawer makes the page behind it inert, and the arrows in a raw-data box scroll that box.
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

type Listener = (event: { matches: boolean }) => void
let narrow = false
const listeners = new Set<Listener>()

beforeEach(() => {
  narrow = false
  listeners.clear()
  vi.stubGlobal('matchMedia', (query: string) => ({
    get matches() {
      return query.includes('max-width: 480px') ? narrow : false
    },
    media: query,
    addEventListener: (_: string, fn: Listener) => listeners.add(fn),
    removeEventListener: (_: string, fn: Listener) => listeners.delete(fn),
  }))
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function setup(search: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}${search}`],
  })
  const user = userEvent.setup()
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <header data-testid="top-nav">
          <button type="button">Switch to dark theme</button>
        </header>
        <main id="main-content">
          <RouterProvider router={router} />
        </main>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { user }
}

const drawer = () => screen.getByRole('complementary', { name: 'Evidence detail' })
const main = () => document.getElementById('main-content') as HTMLElement
const heading = () => within(drawer()).getByRole('heading', { level: 2 })

describe('placement', () => {
  it('starts below the header and runs to the bottom, instead of covering the full height', async () => {
    setup('?ev=E-C-002')
    await screen.findByRole('article', { name: 'Hypothesis 1' })
    const classes = drawer().className
    expect(classes).toMatch(/top-\[var\(--rt-header-height,3\.5rem\)\]/)
    expect(classes).toMatch(/\bbottom-0\b/)
    expect(classes).not.toMatch(/\binset-y-0\b/)
  })

  it('is rendered outside the page content, so the page can be made inert without it', async () => {
    setup('?ev=E-C-002')
    await screen.findByRole('article', { name: 'Hypothesis 1' })
    expect(main().contains(drawer())).toBe(false)
    expect(drawer().parentElement).toBe(document.body)
  })
})

describe('the page behind a full-width drawer', () => {
  it('is inert while the drawer is open on a narrow screen, and usable again once it closes', async () => {
    narrow = true
    const { user } = setup('?ev=E-C-002')
    await screen.findByRole('article', { name: 'Hypothesis 1' })
    expect(main().hasAttribute('inert')).toBe(true)
    // The header is outside the inert part.
    expect(screen.getByTestId('top-nav').closest('[inert]')).toBeNull()

    await user.keyboard('{Escape}')
    expect(main().hasAttribute('inert')).toBe(false)
  })

  it('is never inert where the drawer leaves the page visible beside it', async () => {
    setup('?ev=E-C-002')
    await screen.findByRole('article', { name: 'Hypothesis 1' })
    expect(main().hasAttribute('inert')).toBe(false)
  })

  it('follows the screen width while the drawer is open', async () => {
    setup('?ev=E-C-002')
    await screen.findByRole('article', { name: 'Hypothesis 1' })
    expect(main().hasAttribute('inert')).toBe(false)
    narrow = true
    act(() => listeners.forEach((fn) => fn({ matches: true })))
    expect(main().hasAttribute('inert')).toBe(true)
    narrow = false
    act(() => listeners.forEach((fn) => fn({ matches: false })))
    expect(main().hasAttribute('inert')).toBe(false)
  })
})

describe('arrows in a raw-data box', () => {
  it('scroll the box and do not step the drawer; elsewhere in the drawer they still step', async () => {
    // Every box overflows: the spans table is wider than the drawer.
    vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(900)
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(300)
    setup('?ev=E-T-002')
    await screen.findByRole('article', { name: 'Hypothesis 1' })
    const box = await within(drawer()).findByRole('region', { name: 'Spans, scrolls sideways' })
    expect(box.getAttribute('tabindex')).toBe('0')
    const scrollBy = vi.fn()
    box.scrollBy = scrollBy as unknown as typeof box.scrollBy

    box.focus()
    fireEvent.keyDown(box, { key: 'ArrowRight' })
    expect(scrollBy).toHaveBeenCalledWith(expect.objectContaining({ left: 40 }))
    expect(heading().textContent).toBe('E-T-002')

    fireEvent.keyDown(heading(), { key: 'ArrowRight' })
    expect(heading().textContent).not.toBe('E-T-002')
  })
})
