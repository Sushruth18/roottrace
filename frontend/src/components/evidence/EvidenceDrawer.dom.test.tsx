// The evidence drawer in the incident page: URL, focus and keys (DESIGN.md, Evidence drawer).
// Markup is checked in EvidenceDrawer.test.mjs; this file needs a DOM.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { listEvidence } from '@/lib/api'
import { s7EvidenceItems, s7IncidentId, s7Investigation } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import type { EvidenceItem } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listEvidence: vi.fn(),
}))

// 48 items, as on INC-0017: the S7 mock's 14 (so the board's chips are valid), then generated log clusters.
const items: EvidenceItem[] = [
  ...s7EvidenceItems,
  ...Array.from({ length: 48 - s7EvidenceItems.length }, (_, i) => ({
    ...s7EvidenceItems[0],
    id: `E-L-${String(101 + i)}` as EvidenceItem['id'],
    type: 'log_cluster' as const,
    summary: { text: `generated log cluster ${i + 1}` },
  })),
]
const at = (position: number) => items[position - 1].id

function setup(search = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter(
    [{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }],
    { initialEntries: [`/incidents/${s7IncidentId}${search}`] },
  )
  const user = userEvent.setup()
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { client, router, user }
}

const board = () => screen.findByRole('region', { name: 'All the evidence' })
const drawer = () => screen.getByRole('complementary', { name: 'Evidence detail' })
const heading = () => within(drawer()).getByRole('heading', { level: 2 })
const evParam = (router: ReturnType<typeof setup>['router']) =>
  new URLSearchParams(router.state.location.search).get('ev')
const focused = () => document.activeElement
/** The not-found line, whose ID is in its own span (translate="no"), so match on the paragraph's text. */
const notFound = (id: string) => (_: string, el: Element | null) =>
  el?.tagName === 'P' && el.textContent === `${id} isn't in this investigation`

/** The chip for an ID in the answer, which is the first on the page. */
const chip = (id: string, nth = 0) => screen.getAllByRole('button', { name: new RegExp(`^${id}\\b`) })[nth]
const rowButton = async (id: string) =>
  within(await board()).getByRole('button', { name: id })

beforeEach(() => {
  vi.mocked(listEvidence).mockReset()
  vi.mocked(listEvidence).mockResolvedValue(items)
})

describe('opening', () => {
  it('a chip sets ?ev= and replaces the history entry, not pushes', async () => {
    const { router, user } = setup('?tab=diagnosis')
    await board()
    expect(router.state.historyAction).toBe('POP')

    await user.click(chip('E-C-002'))

    expect(evParam(router)).toBe('E-C-002')
    expect(new URLSearchParams(router.state.location.search).get('tab')).toBe('diagnosis')
    expect(router.state.historyAction).toBe('REPLACE')
  })

  it('moves focus to the heading on first open, and a swap leaves focus where the reader is', async () => {
    const { router, user } = setup()
    await board()

    const first = chip('E-C-002')
    await user.click(first)
    expect(focused()).toBe(heading())
    expect(heading().textContent).toBe('E-C-002')
    expect(first.getAttribute('aria-expanded')).toBe('true')

    const second = chip('E-M-004')
    await user.click(second)
    expect(evParam(router)).toBe('E-M-004')
    expect(heading().textContent).toBe('E-M-004')
    expect(focused()).toBe(second)
    expect(first.getAttribute('aria-expanded')).toBe('false')
    expect(second.getAttribute('aria-expanded')).toBe('true')
  })

  it('a deep link opens on load with focus on the heading', async () => {
    setup(`?ev=${at(5)}`)
    await screen.findByText('5 of 48')
    expect(heading().textContent).toBe(at(5))
    expect(focused()).toBe(heading())
  })
})

describe('stepping', () => {
  it('next from item 12 goes to item 13 of 48, past the 12 visible rows', async () => {
    const { router, user } = setup(`?ev=${at(12)}`)
    await screen.findByText('12 of 48')

    await user.click(within(drawer()).getByRole('button', { name: 'Next evidence' }))

    expect(screen.getByText('13 of 48')).toBeTruthy()
    expect(heading().textContent).toBe(at(13))
    expect(evParam(router)).toBe(at(13))
    expect(router.state.historyAction).toBe('REPLACE')
  })

  it('at the first item the previous button disables and focus moves to the heading', async () => {
    const { user } = setup(`?ev=${at(2)}`)
    await screen.findByText('2 of 48')

    await user.click(within(drawer()).getByRole('button', { name: 'Previous evidence' }))

    expect(screen.getByText('1 of 48')).toBeTruthy()
    const prev = within(drawer()).getByRole('button', { name: 'Previous evidence' })
    expect((prev as HTMLButtonElement).disabled).toBe(true)
    expect(focused()).toBe(heading())
    // No wrapping: the arrow key at the start stays at the start.
    await user.keyboard('{ArrowLeft}')
    expect(screen.getByText('1 of 48')).toBeTruthy()
  })

  it('at the last item the next button disables and focus moves to the heading', async () => {
    const { user } = setup(`?ev=${at(47)}`)
    await screen.findByText('47 of 48')

    await user.click(within(drawer()).getByRole('button', { name: 'Next evidence' }))

    expect(screen.getByText('48 of 48')).toBeTruthy()
    const next = within(drawer()).getByRole('button', { name: 'Next evidence' })
    expect((next as HTMLButtonElement).disabled).toBe(true)
    expect(focused()).toBe(heading())
  })

  it('stepping to a middle item keeps focus on the button', async () => {
    const { user } = setup(`?ev=${at(10)}`)
    await screen.findByText('10 of 48')
    const next = within(drawer()).getByRole('button', { name: 'Next evidence' })

    await user.click(next)

    expect(focused()).toBe(next)
  })

  it('the arrow keys step while focus is inside the drawer', async () => {
    const { router, user } = setup(`?ev=${at(5)}`)
    await screen.findByText('5 of 48')

    await user.keyboard('{ArrowRight}') // focus is on the heading
    expect(evParam(router)).toBe(at(6))
    await user.keyboard('{ArrowLeft}{ArrowLeft}')
    expect(evParam(router)).toBe(at(4))
  })

  it('the arrow keys do nothing outside the drawer', async () => {
    const { router, user } = setup(`?ev=${at(5)}`)
    await screen.findByText('5 of 48')

    // The evidence table, then a service on the map (which has its own keys).
    ;(await rowButton(at(1))).focus()
    await user.keyboard('{ArrowRight}{ArrowLeft}')
    screen.getAllByRole('button', { name: /^Filter by / })[0].focus()
    await user.keyboard('{ArrowRight}{ArrowLeft}')

    expect(evParam(router)).toBe(at(5))
    expect(heading().textContent).toBe(at(5))
  })
})

describe('closing', () => {
  it('Esc closes and returns focus to the opener', async () => {
    const { router, user } = setup()
    await board()
    const opener = chip('E-C-002')
    await user.click(opener)

    await user.keyboard('{Escape}')

    expect(evParam(router)).toBeNull()
    expect(drawer().className).toContain('hidden')
    expect(focused()).toBe(opener)
  })

  it('the latest trigger is the opener after a swap', async () => {
    const { user } = setup()
    await board()
    await user.click(chip('E-C-002'))
    const latest = await rowButton(at(3))
    await user.click(latest)

    await user.click(within(drawer()).getByRole('button', { name: 'Close evidence' }))

    expect(focused()).toBe(latest)
  })

  it('with the opener gone from a collapsed row, focus goes to the evidence table heading', async () => {
    const { user } = setup()
    await user.click(await screen.findByRole('button', { name: 'Show all 48 rows' }))
    await user.click(await rowButton(at(20)))
    await user.click(screen.getByRole('button', { name: 'Show first 12 rows' }))
    expect(screen.queryByRole('button', { name: at(20) })).toBeNull()

    await user.keyboard('{Escape}')

    expect(focused()).toBe(within(await board()).getByRole('heading', { name: 'All the evidence' }))
  })

  it('with the opener gone and no evidence table on the page, focus goes to the selected tab', async () => {
    const { user } = setup()
    await board()
    await user.click(chip('E-C-002'))
    await user.click(screen.getByRole('tab', { name: 'Timeline' }))
    expect(screen.queryByRole('region', { name: 'All the evidence' })).toBeNull()

    await user.keyboard('{Escape}')

    expect(focused()).toBe(screen.getByRole('tab', { name: 'Timeline' }))
  })
})

describe('missing and loading', () => {
  it('an ID that is not in the investigation says so and offers a close button', async () => {
    const { router, user } = setup('?ev=E-X-999')

    await screen.findByText(notFound('E-X-999'))
    expect(heading().textContent).toBe('E-X-999')
    expect(within(drawer()).queryByRole('button', { name: 'Next evidence' })).toBeNull()

    await user.click(within(drawer()).getByRole('button', { name: 'Close evidence' }))
    expect(evParam(router)).toBeNull()
  })

  it('a refetch shows "Loading evidence…", not the not-found line', async () => {
    const { client } = setup('?ev=E-X-999')
    await screen.findByText(notFound('E-X-999'))

    vi.mocked(listEvidence).mockReturnValue(new Promise(() => {}))
    act(() => {
      void client.invalidateQueries({ queryKey: ['evidence', s7Investigation.id] })
    })

    await screen.findByText('Loading evidence…')
    expect(screen.queryByText(notFound('E-X-999'))).toBeNull()
  })

  it('a first load shows "Loading evidence…" too', async () => {
    vi.mocked(listEvidence).mockReturnValue(new Promise(() => {}))
    setup(`?ev=${at(3)}`)

    await screen.findByText('Loading evidence…')
    await waitFor(() => expect(heading().textContent).toBe(at(3)))
  })
})

describe('the evidence table\'s row toggle', () => {
  it('keeps its changing label and carries no aria-expanded', async () => {
    const { user } = setup()
    const show = await screen.findByRole('button', { name: 'Show all 48 rows' })
    expect(show.hasAttribute('aria-expanded')).toBe(false)
    expect(show.getAttribute('aria-controls')).toBeTruthy()

    await user.click(show)
    const hide = screen.getByRole('button', { name: 'Show first 12 rows' })
    expect(hide.hasAttribute('aria-expanded')).toBe(false)

    await user.click(hide)
    expect(screen.getByRole('button', { name: 'Show all 48 rows' }).hasAttribute('aria-expanded')).toBe(false)
  })
})
