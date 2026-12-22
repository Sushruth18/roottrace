// Storm to answer: the Investigating tile settles into the answer only when the result has loaded,
// plays once for a run the user watched, and never celebrates a failed or degraded run.
import { act, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import { EMPTY_RUN, reduceRun, type RunState, type StepEvent } from '@/lib/investigationRun'
import { s7IncidentSummary, s7Investigation } from '@/mocks/s7'
import type { Investigation } from '@/types/api'

const T0 = Date.parse('2026-12-22T10:00:00Z')
const finished: Investigation = s7Investigation
const running = (status: Investigation['status'] = 'gemini', id = finished.id): Investigation => ({
  ...finished,
  id,
  status,
  finished_at: null,
  hypotheses: [],
  summary: null,
  evidence_ids: [],
  llm_calls: [],
  model: null,
})

function ev(step: string, seconds: number, extra: Partial<StepEvent> = {}): StepEvent {
  return {
    investigationId: finished.id,
    step,
    at: new Date(T0 + seconds * 1000).toISOString(),
    detail: null,
    receivedAt: T0 + seconds * 1000,
    source: 'stream',
    ...extra,
  }
}
const runOf = (...events: StepEvent[]): RunState => events.reduce(reduceRun, EMPTY_RUN)

let reduced = false
let startViewTransition: ReturnType<typeof vi.fn> | undefined

beforeEach(() => {
  reduced = false
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('prefers-reduced-motion') && reduced,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
  // A browser calls the update later, from outside React; so does this.
  startViewTransition = vi.fn((update: () => void) => {
    queueMicrotask(update)
    return { finished: Promise.resolve() }
  })
  Object.assign(document, { startViewTransition })
})
afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(document, 'startViewTransition')
})

function mount(
  investigation: Investigation | null,
  run: RunState = EMPTY_RUN,
  initialExtra: object = {},
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const tree = (inv: Investigation | null, r: RunState, extra: object = {}) => (
    <QueryClientProvider client={client}>
      <DiagnosisTab
        incident={s7IncidentSummary}
        investigation={inv}
        run={r}
        selectedService={null}
        onSelectService={() => {}}
        onClearServiceFilter={() => {}}
        onSelectEvidence={() => {}}
        onOpenActions={() => {}}
        {...extra}
      />
    </QueryClientProvider>
  )
  const view = render(tree(investigation, run, initialExtra))
  return {
    ...view,
    update: async (inv: Investigation | null, r: RunState, extra: object = {}) => {
      await act(async () => {
        view.rerender(tree(inv, r, extra))
      })
    },
  }
}

const answer = () => screen.queryByRole('article', { name: 'Hypothesis 1' })
const tile = () => screen.queryByRole('region', { name: 'Investigation in progress' })
const announcer = () => screen.getByTestId('run-announcer')

describe('a finished incident', () => {
  it('opens straight to its answer: no transition, no announcement, no Investigating tile', async () => {
    const view = mount(finished, runOf(ev('done', 30)))
    expect(answer()).toBeTruthy()
    expect(tile()).toBeNull()
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(announcer().textContent).toBe('')
    // A later refetch of the same result is not a new run.
    await view.update({ ...finished }, runOf(ev('done', 30)))
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(announcer().textContent).toBe('')
  })
})

describe('a run in progress', () => {
  it('shows the real steps with their state, and no answer', () => {
    mount(running('scoring'), runOf(ev('collecting', 0), ev('scoring', 5)))
    const steps = screen.getByRole('list', { name: 'Investigation steps' })
    const rows = Array.from(steps.querySelectorAll('li')).map((li) => li.getAttribute('data-state'))
    expect(rows).toEqual(['done', 'current', 'waiting', 'waiting'])
    expect(tile()).toBeTruthy()
    expect(answer()).toBeNull()
    expect(screen.getByText('Nothing here is a finding yet.')).toBeTruthy()
    expect(tile()?.textContent).not.toMatch(/%|remaining|left/i)
  })

  it('says it is still waiting when no step has arrived for a while, and not before', () => {
    vi.useFakeTimers({ now: T0 + 6_000 })
    const run = runOf(ev('collecting', 0), ev('gemini', 5))
    const view = mount(running('gemini'), run)
    expect(screen.queryByText(/still waiting/i)).toBeNull()
    act(() => void vi.advanceTimersByTime(25_000))
    expect(screen.getByText(/still waiting for the next step/i)).toBeTruthy()
    view.unmount()
    vi.useRealTimers()
  })

  it('holds the answer back until the backend result has loaded', async () => {
    const view = mount(running('verifying'), runOf(ev('collecting', 0), ev('verifying', 30)))
    // The stream says done, but the fetched investigation has not caught up.
    await view.update(running('verifying'), runOf(ev('collecting', 0), ev('done', 33)))
    expect(answer()).toBeNull()
    expect(tile()).toBeTruthy()
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(announcer().textContent).toBe('')
    // The result arrives.
    await view.update(finished, runOf(ev('collecting', 0), ev('done', 33)))
    expect(answer()).toBeTruthy()
    expect(tile()).toBeNull()
    expect(startViewTransition).toHaveBeenCalledTimes(1)
  })

  it('plays once, and announces the finish and the top cause once', async () => {
    const done = runOf(ev('collecting', 0), ev('done', 33))
    const view = mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)))
    await view.update(finished, done)
    expect(startViewTransition).toHaveBeenCalledTimes(1)
    const text = announcer().textContent ?? ''
    expect(text).toMatch(/^Investigation finished\./)
    expect(text).toContain(finished.hypotheses[0].suspected_service)
    // Same result again, a later refetch, a changed prop: nothing replays or re-announces.
    await view.update({ ...finished }, done, { selectedEvidenceId: 'E-M-001' })
    expect(startViewTransition).toHaveBeenCalledTimes(1)
    expect(announcer().textContent).toBe(text)
  })

  it('swaps instantly, with no transition, under reduced motion', async () => {
    reduced = true
    const view = mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)))
    await view.update(finished, runOf(ev('collecting', 0), ev('done', 33)))
    expect(answer()).toBeTruthy()
    expect(tile()).toBeNull()
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(announcer().textContent).toMatch(/^Investigation finished\./)
  })

  it('swaps instantly when the browser has no view transitions', async () => {
    Reflect.deleteProperty(document, 'startViewTransition')
    const view = mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)))
    await view.update(finished, runOf(ev('collecting', 0), ev('done', 33)))
    expect(answer()).toBeTruthy()
  })
})

describe('the service map', () => {
  const settle = () =>
    act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50))
    })
  const mapLabel = () => document.querySelector('svg[aria-label^="Service map"]')?.getAttribute('aria-label') ?? ''

  it('draws no likely origin while the run is in progress, and does once the answer is shown', async () => {
    const view = mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)))
    await settle()
    expect(mapLabel()).toContain('No likely origin yet')
    await view.update(finished, runOf(ev('collecting', 0), ev('done', 33)))
    await settle()
    expect(mapLabel()).toMatch(/is the likely origin/)
  })

  it('does not keep the old origin during a re-run', async () => {
    const view = mount(finished, runOf(ev('done', 30)))
    await settle()
    expect(mapLabel()).toMatch(/is the likely origin/)
    await view.update(finished, runOf(ev('done', 30), ev('collecting', 120, { investigationId: 'inv-next' })))
    await settle()
    expect(mapLabel()).toContain('No likely origin yet')
  })
})

describe('failed and degraded runs', () => {
  it('a failed run never shows an answer, plays nothing and says why', async () => {
    const view = mount(running('scoring'), runOf(ev('collecting', 0), ev('scoring', 5)))
    const failed: Investigation = {
      ...running('failed'),
      status: 'failed',
      error: 'telemetry source unreachable',
    }
    await view.update(
      failed,
      runOf(ev('collecting', 0), ev('failed', 7, { detail: { reason: 'telemetry source unreachable' } })),
    )
    expect(answer()).toBeNull()
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(screen.getByRole('region', { name: 'Investigation failed' })).toBeTruthy()
    expect(screen.getAllByText(/telemetry source unreachable/i).length).toBeGreaterThan(0)
    expect(announcer().textContent).toMatch(/failed/i)
    expect(announcer().textContent).not.toMatch(/finished/i)
  })

  it('a degraded run with no model answer shows its reason and plays nothing', async () => {
    const view = mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)))
    const degraded: Investigation = {
      ...running('degraded'),
      status: 'degraded',
      degraded: true,
      degraded_reason: 'gemini timeout after 3 attempts',
    }
    await view.update(
      degraded,
      runOf(
        ev('collecting', 0),
        ev('degraded', 40, { detail: { degraded_reason: 'gemini timeout after 3 attempts' } }),
      ),
    )
    expect(answer()).toBeNull()
    expect(startViewTransition).not.toHaveBeenCalled()
    expect(screen.getAllByText(/gemini timeout after 3 attempts/i).length).toBeGreaterThan(0)
    expect(announcer().textContent).not.toMatch(/top cause/i)
  })
})

describe('a lost event stream', () => {
  it('falls back to polling and says so', () => {
    mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)), {
      connectionState: 'reconnecting',
      pollingMs: 3000,
    })
    expect(screen.getByText(/live updates lost/i)).toBeTruthy()
    expect(screen.getByText(/every 3 s/i)).toBeTruthy()
  })

  it('says nothing about it while the stream is live', () => {
    mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)), {
      connectionState: 'live',
    })
    expect(screen.queryByText(/live updates lost/i)).toBeNull()
  })
})

describe('a re-run', () => {
  it('hides the old answer as soon as a new run is known, even before its data loads', async () => {
    const view = mount(finished, runOf(ev('done', 30)))
    expect(answer()).toBeTruthy()
    // The stream announced a newer run; the fetched investigation is still the old one.
    const next = runOf(
      ev('done', 30),
      ev('collecting', 120, { investigationId: 'inv-next' }),
    )
    await view.update(finished, next)
    expect(answer()).toBeNull()
    expect(tile()).toBeTruthy()
    expect(screen.getByText(/previous answer is not shown/i)).toBeTruthy()
  })

  it('plays the transition again when the new run is watched to its end', async () => {
    const view = mount(finished, runOf(ev('done', 30)))
    const id = 'inv-next'
    await view.update(running('gemini', id), runOf(ev('collecting', 120, { investigationId: id })))
    expect(answer()).toBeNull()
    await view.update(
      { ...finished, id },
      runOf(
        ev('collecting', 120, { investigationId: id }),
        ev('done', 150, { investigationId: id }),
      ),
    )
    expect(answer()).toBeTruthy()
    expect(startViewTransition).toHaveBeenCalledTimes(1)
  })
})

describe('focus and clicks', () => {
  it('the swap does not move focus, scroll the page or call focus() itself', async () => {
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    const view = mount(running('gemini'), runOf(ev('collecting', 0), ev('gemini', 5)))
    // The map's nodes are in both layouts, so focus on one has somewhere to stay.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50))
    })
    const node = document.querySelector<HTMLElement>('[data-map-node]')
    expect(node).toBeTruthy()
    node?.focus()
    expect(document.activeElement).toBe(node)
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    await view.update(finished, runOf(ev('collecting', 0), ev('done', 33)))
    expect(answer()).toBeTruthy()
    expect(document.activeElement).toBe(node)
    expect(focus).not.toHaveBeenCalled()
    expect(scrollTo).not.toHaveBeenCalled()
    expect(scrollIntoView).not.toHaveBeenCalled()
  })
})
