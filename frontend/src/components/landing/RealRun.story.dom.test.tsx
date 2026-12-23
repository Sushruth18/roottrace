// The run as a scroll story. On wide screens that allow motion, one drawing is pinned beside the steps and
// shows the step the reader is on; elsewhere each step has its own still drawing. The drawing is an extra:
// hidden from screen readers, and the steps' text is all there without it.
import { act, cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { HeroTrace } from '@/components/landing/HeroTrace'
import { RealRun } from '@/components/landing/RealRun'
import { StoryDrawing } from '@/components/landing/StoryDrawing'
import { STORY_QUERY } from '@/landing/story'
import { otherRun } from '@/test/otherRun'

/** What a drawing shows: the parts that are on, in document order. */
function shown(drawing: Element) {
  return [...drawing.querySelectorAll('[data-part][data-on="true"]')].map((el) => el.getAttribute('data-part'))
}
/** The labels that are on, as text. */
function labels(drawing: Element) {
  return [...drawing.querySelectorAll('[data-label][data-on="true"]')].map((el) => el.textContent)
}

const ALL_SPIKES = ['spike-gateway', 'spike-order', 'spike-payment']
const EXPECTED: Record<number, { parts: string[]; labels: string[] }> = {
  0: { parts: [], labels: ['gateway', 'order', 'payment'] },
  1: { parts: ALL_SPIKES, labels: ['gateway', 'order', 'payment'] },
  2: { parts: [...ALL_SPIKES, 'bracket'], labels: ['gateway', 'order', 'payment', 'INC-0017'] },
  3: {
    parts: [...ALL_SPIKES, 'bracket', 'cause', 'origin'],
    labels: ['gateway', 'order', 'payment', 'INC-0017', 'payment', '1.5.0'],
  },
  4: {
    parts: [...ALL_SPIKES, 'bracket', 'cause', 'origin', 'approved'],
    labels: ['gateway', 'order', 'payment', 'INC-0017', 'payment', '1.4.0', 'approved by a person'],
  },
  5: {
    parts: ['origin', 'approved'],
    labels: ['gateway', 'order', 'payment', 'Healthy for 30 s, then verified', 'payment', '1.4.0', 'approved by a person'],
  },
}

describe('the drawing at each step', () => {
  for (const [step, want] of Object.entries(EXPECTED)) {
    it(`shows step ${step} as it should`, () => {
      const { container } = render(<StoryDrawing step={Number(step)} />)
      const drawing = container.querySelector('[data-story-step]')!
      expect(drawing.getAttribute('data-story-step')).toBe(step)
      expect(shown(drawing)).toEqual(want.parts)
      expect(labels(drawing)).toEqual(want.labels)
    })
  }

  it('fades the fault line at step 5 but keeps it drawn, so step 4 brings it back; step 2 undraws it', () => {
    const at = (step: number) => {
      const c = render(<StoryDrawing step={step} />).container
      return {
        faded: c.querySelector('[data-part="cause"]')!.getAttribute('data-faded'),
        drawn: c.querySelector('mask[id$="-cause"] path')!.getAttribute('data-on'),
      }
    }
    expect(at(2)).toEqual({ faded: 'false', drawn: 'false' })
    expect(at(3)).toEqual({ faded: 'false', drawn: 'true' })
    expect(at(4)).toEqual({ faded: 'false', drawn: 'true' })
    expect(at(5)).toEqual({ faded: 'true', drawn: 'true' })
  })

  it('is hidden from screen readers and holds nothing to tab to', () => {
    const { container } = render(<StoryDrawing step={4} />)
    const drawing = container.firstElementChild!
    expect(drawing.getAttribute('aria-hidden')).toBe('true')
    expect(drawing.querySelector('a, button, input, [tabindex]')).toBeNull()
  })

  it('never uses green, even for the verified recovery', () => {
    const { container } = render(<StoryDrawing step={5} live />)
    const GREEN = /healthy|green|#17703D|#5BD48C/i
    for (const el of container.querySelectorAll('*')) {
      for (const attr of ['class', 'fill', 'stroke', 'style', 'color']) {
        expect(el.getAttribute(attr) ?? '', `${el.tagName} ${attr}`).not.toMatch(GREEN)
      }
    }
  })

  it('draws a different picture from different facts', () => {
    const facts = otherRun()

    const ours = render(<StoryDrawing step={3} />).container
    const theirs = render(<StoryDrawing step={3} facts={facts} />).container
    expect(labels(theirs)).toEqual(['gateway', 'order', 'payment', 'INC-0042', 'payment', '2.4.0'])
    const spike = (c: Element, s: string) => c.querySelector(`[data-part="spike-${s}"] path`)!.getAttribute('d')
    expect(spike(theirs, 'gateway')).not.toBe(spike(ours, 'gateway'))
    const label = (c: Element, s: string) => (c.querySelector(`[data-spike-label="${s}"]`) as HTMLElement).style.top
    expect(label(theirs, 'gateway')).not.toBe(label(ours, 'gateway'))

    const approved = render(<StoryDrawing step={4} facts={facts} />).container
    expect(labels(approved)).toEqual(['gateway', 'order', 'payment', 'INC-0042', 'payment', '2.3.1', 'approved by a person'])
    const recovered = render(<StoryDrawing step={5} facts={facts} />).container
    expect(labels(recovered)).toContain('Healthy for 45 s, then verified')
  })
})

// --- The pinned drawing, driven by scroll -------------------------------------------------------------------

let storyMatches = true
let viewportHeight = 800
let scrollY = 0
/** Where each step's top sits on the page, before scrolling. */
const PAGE_TOPS = [1000, 1600, 2200, 2800, 3400]

function stubMatchMedia() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === STORY_QUERY ? storyMatches : false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
}

function stubLayout() {
  vi.stubGlobal('innerHeight', viewportHeight)
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const list = this.parentElement
    const index = list?.hasAttribute('data-story-steps') ? [...list.children].indexOf(this) : -1
    const top = index >= 0 ? PAGE_TOPS[index] - scrollY : 0
    return { top, bottom: top + 500, left: 0, right: 0, width: 0, height: 500, x: 0, y: top, toJSON() {} } as DOMRect
  })
}

/** A stand-in for the browser's IntersectionObserver: `scrollTo` reports each observed step as the browser would. */
let observers: FakeObserver[] = []
class FakeObserver {
  targets: Element[] = []
  readonly callback: IntersectionObserverCallback
  readonly options?: IntersectionObserverInit
  constructor(callback: IntersectionObserverCallback, options?: IntersectionObserverInit) {
    this.callback = callback
    this.options = options
    observers.push(this)
  }
  observe(target: Element) {
    this.targets.push(target)
  }
  unobserve() {}
  disconnect() {
    this.targets = []
  }
  takeRecords() {
    return []
  }
}

/** Scrolls the page: the observer reports where each step now is against the reading line (mid-screen). */
async function scrollTo(y: number) {
  scrollY = y
  const line = viewportHeight / 2
  await act(async () => {
    for (const observer of observers) {
      const entries = observer.targets.map((target) => {
        const rect = target.getBoundingClientRect()
        return {
          target,
          boundingClientRect: rect,
          rootBounds: { top: 0, bottom: line },
          isIntersecting: rect.top < line && rect.bottom > 0,
        } as unknown as IntersectionObserverEntry
      })
      if (entries.length) observer.callback(entries, observer as unknown as IntersectionObserver)
    }
  })
}

function renderRun() {
  return render(
    <MemoryRouter>
      <RealRun />
    </MemoryRouter>,
  )
}

const pinned = () => document.querySelector('[data-story-live]')!
/** The scroll offset that puts step n's top (1 to 5) exactly on the reading line, the middle of the screen. */
const atStep = (n: number) => PAGE_TOPS[n - 1] - viewportHeight / 2

beforeEach(() => {
  storyMatches = true
  viewportHeight = 800
  scrollY = 0
  observers = []
  stubMatchMedia()
  stubLayout()
  vi.stubGlobal('IntersectionObserver', FakeObserver)
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('on a wide screen that allows motion', () => {
  it('pins one drawing beside the steps, and no still drawings', () => {
    renderRun()
    expect(document.querySelectorAll('[data-story-live]')).toHaveLength(1)
    expect(document.querySelectorAll('[data-story-step]')).toHaveLength(1)
  })

  it('follows the reader down, one step at a time, with transitions', async () => {
    renderRun()
    expect(pinned().getAttribute('data-story-step')).toBe('0')
    for (const n of [1, 2, 3, 4, 5]) {
      await scrollTo(atStep(n))
      expect(pinned().getAttribute('data-story-step')).toBe(String(n))
      expect(pinned().hasAttribute('data-instant')).toBe(false)
      expect(shown(pinned())).toEqual(EXPECTED[n].parts)
    }
  })

  it('reverses as the reader scrolls back up', async () => {
    renderRun()
    for (const n of [1, 2, 3, 4, 5]) await scrollTo(atStep(n))
    for (const n of [4, 3, 2, 1]) {
      await scrollTo(atStep(n))
      expect(pinned().getAttribute('data-story-step')).toBe(String(n))
      expect(pinned().hasAttribute('data-instant')).toBe(false)
      expect(shown(pinned())).toEqual(EXPECTED[n].parts)
      expect(labels(pinned())).toEqual(EXPECTED[n].labels)
    }
    await scrollTo(0)
    expect(shown(pinned())).toEqual([])
  })

  it('shows the right step at once when the page loads halfway down', () => {
    scrollY = atStep(4) + 10
    renderRun()
    expect(pinned().getAttribute('data-story-step')).toBe('4')
    expect(pinned().hasAttribute('data-instant')).toBe(true)
    expect(shown(pinned())).toEqual(EXPECTED[4].parts)
  })

  it('jumps without transitions when the reader skips steps', async () => {
    renderRun()
    await scrollTo(atStep(1))
    await scrollTo(atStep(5))
    expect(pinned().getAttribute('data-story-step')).toBe('5')
    expect(pinned().hasAttribute('data-instant')).toBe(true)
    await scrollTo(atStep(4))
    expect(pinned().hasAttribute('data-instant')).toBe(false)
  })

  it('leaves scrolling to the browser: no scroll, wheel or touch listener, only an observer on the reading line', () => {
    const add = vi.spyOn(window, 'addEventListener')
    const addOnDocument = vi.spyOn(document, 'addEventListener')
    renderRun()
    const types = [...add.mock.calls, ...addOnDocument.mock.calls].map(([type]) => String(type))
    expect(types.filter((t) => ['scroll', 'wheel', 'touchstart', 'touchmove', 'keydown'].includes(t))).toEqual([])
    expect(observers).toHaveLength(1)
    expect(observers[0].options).toMatchObject({ rootMargin: '0px 0px -50% 0px' })
    expect(observers[0].targets).toHaveLength(5)
  })
})

describe('below 1100px, or with reduced motion', () => {
  beforeEach(() => {
    storyMatches = false
  })

  it('has no pinned drawing: each step has its own still drawing of that step', () => {
    renderRun()
    expect(document.querySelector('[data-story-live]')).toBeNull()
    const steps = [...document.querySelectorAll('[data-story-steps] > li')]
    expect(steps).toHaveLength(5)
    steps.forEach((step, i) => {
      const drawings = step.querySelectorAll('[data-story-step]')
      expect(drawings).toHaveLength(1)
      expect(drawings[0].getAttribute('data-story-step')).toBe(String(i + 1))
      expect(shown(drawings[0])).toEqual(EXPECTED[i + 1].parts)
    })
  })

  it('does not change on scroll', async () => {
    renderRun()
    const before = [...document.querySelectorAll('[data-story-step]')].map((d) => d.getAttribute('data-story-step'))
    await scrollTo(atStep(3))
    const after = [...document.querySelectorAll('[data-story-step]')].map((d) => d.getAttribute('data-story-step'))
    expect(after).toEqual(before)
  })
})

describe('the steps without the drawing', () => {
  /** The section's text with every drawing taken out. */
  function textWithoutDrawings() {
    const section = screen.getByRole('region', { name: 'A real run: INC-0017' }).cloneNode(true) as Element
    section.querySelectorAll('[data-story-drawing]').forEach((d) => d.remove())
    return section.textContent ?? ''
  }

  it('keeps every step’s text and evidence, pinned or still, and the same either way', () => {
    renderRun()
    const pinnedText = textWithoutDrawings()
    for (const want of [
      'The alerts',
      'One incident',
      'The cause',
      'A person approves',
      'Verified recovery',
      '1 incident',
      'E-C-001',
      'E-L-003',
      'E-T-002',
      'E-V-001',
      '+ image (payment): shoplite:payment-1.4.0',
      'Written by gemini-3.6-flash',
      'Healthy from',
    ]) {
      expect(pinnedText).toContain(want)
    }
    cleanup()
    storyMatches = false
    renderRun()
    expect(textWithoutDrawings()).toBe(pinnedText)
  })

  it('leaves the drawings out of what a screen reader reads', () => {
    renderRun()
    const run = screen.getByRole('region', { name: 'A real run: INC-0017' })
    for (const drawing of run.querySelectorAll('[data-story-drawing]')) {
      expect(drawing.closest('[aria-hidden="true"]')).toBeTruthy()
    }
    expect(within(run).getAllByRole('heading', { level: 3 })).toHaveLength(5)
  })
})

describe('the hero line', () => {
  it('draws itself on the first load only, not each time the page is shown again', () => {
    const first = render(<HeroTrace />)
    expect(first.container.querySelector('.rt-hero-draw')).toBeTruthy()
    expect(first.container.querySelector('path[mask]')).toBeTruthy()
    first.unmount()
    const again = render(<HeroTrace />)
    expect(again.container.querySelector('.rt-hero-draw')).toBeNull()
    expect(again.container.querySelector('path[mask]')).toBeNull()
  })
})
