// The incident page end to end on the scripted mock runs: real step events, a result that loads
// after them, an open evidence drawer, and a lost stream. Time is faked; nothing is sent anywhere.
import { act, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { resetMockRuns } from '@/mocks/runPlayer'
import { s7IncidentId } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'

let startViewTransition: ReturnType<typeof vi.fn>

/** speed=10 plays the scripted run (about 35 s) in 3.5 s of fake time; a fetch takes 0.4 s of it. */
function open(scenario: string, search = '') {
  window.history.replaceState({}, '', `/?mock=${scenario}&speed=10`)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const Probe = () => <p data-testid="search">{useLocation().search}</p>
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/incidents/${s7IncidentId}${search}`]}>
        <Routes>
          <Route
            path="/incidents/:id"
            element={
              <>
                <IncidentWorkspacePage />
                <Probe />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const advance = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))
const answer = () => screen.queryByRole('article', { name: 'Hypothesis 1' })
const tile = () => screen.queryByRole('region', { name: 'Investigation in progress' })
const states = () =>
  Array.from(
    screen.getByRole('list', { name: 'Investigation steps' }).querySelectorAll('li'),
  ).map((li) => li.getAttribute('data-state'))

beforeEach(() => {
  vi.useFakeTimers()
  resetMockRuns()
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
  startViewTransition = vi.fn((update: () => void) => {
    queueMicrotask(update)
    return { finished: Promise.resolve() }
  })
  Object.assign(document, { startViewTransition })
})
afterEach(() => {
  resetMockRuns()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  Reflect.deleteProperty(document, 'startViewTransition')
})

describe('a full run', () => {
  it('follows the steps, holds the answer until the result is fetched, and keeps the drawer open', async () => {
    open('run', '?ev=E-C-001')
    await advance(450) // the incident and the running investigation have loaded; collecting began at 120 ms
    expect(tile()).toBeTruthy()
    expect(answer()).toBeNull()
    expect(states()).toEqual(['current', 'waiting', 'waiting', 'waiting'])

    await advance(700) // scoring at 720 ms, gemini at 1020 ms
    expect(states()).toEqual(['done', 'done', 'current', 'waiting'])
    expect(screen.getByLabelText('Evidence detail').className).not.toContain('hidden')

    // The reader is somewhere on the board when the answer arrives.
    const node = document.querySelector<HTMLElement>('[data-map-node]')
    expect(node).toBeTruthy()
    node?.focus()
    const scrolled = vi.spyOn(window, 'scrollTo')

    await advance(2400) // `done` was sent at 3470 ms; the fetch of the result has not come back
    expect(answer()).toBeNull()
    expect(tile()).toBeTruthy()
    expect(startViewTransition).not.toHaveBeenCalled()

    await advance(600) // the result has loaded at 3870 ms
    expect(answer()).toBeTruthy()
    expect(tile()).toBeNull()
    expect(startViewTransition).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('run-announcer').textContent).toMatch(/^Investigation finished\. Top cause: /)

    // The drawer is still open on the same item, and the reader's focus and scroll did not move.
    expect(screen.getByTestId('search').textContent).toContain('ev=E-C-001')
    expect(screen.getByLabelText('Evidence detail').className).not.toContain('hidden')
    expect(document.activeElement).toBe(node)
    expect(scrolled).not.toHaveBeenCalled()

    // Nothing replays.
    await advance(10_000)
    expect(startViewTransition).toHaveBeenCalledTimes(1)
  })
})

describe('failed and degraded runs', () => {
  it('failed: the real state and reason, never an answer, nothing played', async () => {
    open('run-failed')
    await advance(2500)
    expect(answer()).toBeNull()
    expect(screen.getByRole('region', { name: 'Investigation failed' }).textContent).toContain(
      'loki query timed out after 3 attempts',
    )
    expect(startViewTransition).not.toHaveBeenCalled()
  })

  it('degraded: shows why, never an answer, nothing played', async () => {
    open('run-degraded')
    await advance(4500)
    expect(answer()).toBeNull()
    expect(
      screen.getByRole('region', { name: 'Investigation degraded' }).textContent,
    ).toContain('gemini timeout after 3 attempts')
    expect(startViewTransition).not.toHaveBeenCalled()
  })
})

describe('a lost event stream', () => {
  it('says so, polls, and still reaches the answer', async () => {
    open('run-lost')
    await advance(1400) // gemini started at 1020 ms; the stream dropped at 1220 ms
    expect(screen.getByText(/live updates lost/i)).toBeTruthy()
    expect(screen.getByText(/every 3 s/i)).toBeTruthy()
    expect(answer()).toBeNull()

    // The run ends while no events arrive; the next poll finds the result.
    await advance(4500) // polls every 3 s, so one lands after the run ended at 3470 ms
    expect(answer()).toBeTruthy()
    expect(startViewTransition).toHaveBeenCalledTimes(1)
  })
})

describe('a finished incident', () => {
  it('opens straight to its answer when no run is scripted', async () => {
    open('verified')
    await advance(200)
    expect(answer()).toBeTruthy()
    expect(tile()).toBeNull()
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(screen.getByTestId('run-announcer').textContent).toBe('')
  })
})
