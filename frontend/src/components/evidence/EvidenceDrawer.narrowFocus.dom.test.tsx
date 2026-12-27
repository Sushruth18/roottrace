// On a narrow screen the full-width drawer makes the page behind it inert. Closing it hands focus back to
// the chip that opened it, and a browser does not focus an element inside an inert part of the page: focus
// would fall to <body>. So the page must be usable again by the time focus goes back. jsdom does not
// enforce inert, so the test records whether <main> was inert at the moment the chip was focused.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

beforeEach(() => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('max-width: 480px'),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}`],
  })
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <main id="main-content">
          <RouterProvider router={router} />
        </main>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return userEvent.setup()
}

const main = () => document.getElementById('main-content') as HTMLElement

describe('closing the full-width drawer', () => {
  it.each([
    ['Escape', async (user: ReturnType<typeof userEvent.setup>) => user.keyboard('{Escape}')],
    [
      'the close button',
      async (user: ReturnType<typeof userEvent.setup>) =>
        user.click(screen.getByRole('button', { name: /^Close/ })),
    ],
  ])('with %s gives focus back to the proof card after the page stopped being inert', async (_, close) => {
    const user = setup()
    const chip = (await screen.findAllByRole('button', { name: /^E-C-002 ?Change/ }))[0]
    await user.click(chip)
    await screen.findByRole('complementary', { name: 'Evidence detail' })
    expect(main().hasAttribute('inert')).toBe(true)

    const inertWhenFocused: boolean[] = []
    const focus = chip.focus.bind(chip)
    vi.spyOn(chip, 'focus').mockImplementation((options?: FocusOptions) => {
      inertWhenFocused.push(main().hasAttribute('inert'))
      focus(options)
    })

    await close(user)
    expect(main().hasAttribute('inert')).toBe(false)
    expect(inertWhenFocused).toEqual([false])
    expect(document.activeElement).toBe(chip)
  })
})
