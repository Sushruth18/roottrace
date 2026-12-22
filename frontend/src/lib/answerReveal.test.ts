// When the Investigating tile may become the answer, and how that change is made.
import { describe, expect, it, vi } from 'vitest'

import {
  REVEAL_CLASS,
  decideReveal,
  forwardBlockedClicks,
  runReveal,
  type ViewTransitionDoc,
} from '@/lib/answerReveal'

const base = {
  resultLoaded: true,
  watching: true,
  status: 'done' as const,
  hasAnswer: true,
  reducedMotion: false,
  supportsViewTransition: true,
}

describe('decideReveal', () => {
  it('waits until the backend result has loaded, however long that takes', () => {
    expect(decideReveal({ ...base, resultLoaded: false })).toBe('wait')
    expect(decideReveal({ ...base, resultLoaded: false, reducedMotion: true })).toBe('wait')
  })

  it('plays the view transition for a watched, finished run with an answer', () => {
    expect(decideReveal(base)).toBe('transition')
  })

  it('swaps instantly when nobody watched the run finish', () => {
    expect(decideReveal({ ...base, watching: false })).toBe('instant')
  })

  it('swaps instantly under reduced motion', () => {
    expect(decideReveal({ ...base, reducedMotion: true })).toBe('instant')
  })

  it('swaps instantly when the browser has no view transitions', () => {
    expect(decideReveal({ ...base, supportsViewTransition: false })).toBe('instant')
  })

  it('never celebrates a failed or degraded run, or a run with no answer', () => {
    expect(decideReveal({ ...base, status: 'failed', hasAnswer: false })).toBe('instant')
    expect(decideReveal({ ...base, status: 'degraded', hasAnswer: false })).toBe('instant')
    expect(decideReveal({ ...base, status: 'degraded' })).toBe('instant')
    expect(decideReveal({ ...base, hasAnswer: false })).toBe('instant')
  })
})

function fakeDoc() {
  const classes = new Set<string>()
  let finish: () => void = () => {}
  const startViewTransition = vi.fn((cb: () => void) => {
    // The page is in its old state while the callback has not run.
    expect(classes.has(REVEAL_CLASS)).toBe(true)
    cb()
    return {
      finished: new Promise<void>((resolve) => {
        finish = resolve
      }),
    }
  })
  const doc: ViewTransitionDoc = {
    documentElement: {
      classList: {
        add: (c: string) => void classes.add(c),
        remove: (c: string) => void classes.delete(c),
      },
    },
    startViewTransition,
  }
  return { doc, classes, startViewTransition, finish: () => finish() }
}

describe('runReveal', () => {
  it('runs the update exactly once inside a view transition, named only while it plays', async () => {
    const { doc, classes, startViewTransition, finish } = fakeDoc()
    const update = vi.fn()
    runReveal(update, 'transition', doc)
    expect(startViewTransition).toHaveBeenCalledTimes(1)
    expect(update).toHaveBeenCalledTimes(1)
    expect(classes.has(REVEAL_CLASS)).toBe(true)
    finish()
    await Promise.resolve()
    await Promise.resolve()
    expect(classes.has(REVEAL_CLASS)).toBe(false)
  })

  it('swaps without a transition for the instant mode', () => {
    const { doc, startViewTransition } = fakeDoc()
    const update = vi.fn()
    runReveal(update, 'instant', doc)
    expect(update).toHaveBeenCalledTimes(1)
    expect(startViewTransition).not.toHaveBeenCalled()
  })

  it('still runs the update, once, when startViewTransition throws', () => {
    const { doc, classes } = fakeDoc()
    doc.startViewTransition = () => {
      throw new Error('boom')
    }
    const update = vi.fn()
    runReveal(update, 'transition', doc)
    expect(update).toHaveBeenCalledTimes(1)
    expect(classes.has(REVEAL_CLASS)).toBe(false)
  })

  it('does nothing for wait', () => {
    const { doc, startViewTransition } = fakeDoc()
    const update = vi.fn()
    runReveal(update, 'wait', doc)
    expect(update).not.toHaveBeenCalled()
    expect(startViewTransition).not.toHaveBeenCalled()
  })
})

describe('forwardBlockedClicks', () => {
  function button(rect: { x: number; y: number; w: number; h: number }, onClick: () => void) {
    const el = document.createElement('button')
    el.getBoundingClientRect = () =>
      ({ x: rect.x, y: rect.y, left: rect.x, top: rect.y, width: rect.w, height: rect.h, right: rect.x + rect.w, bottom: rect.y + rect.h }) as DOMRect
    el.addEventListener('click', onClick)
    document.body.append(el)
    return el
  }
  const clickRoot = (x: number, y: number) =>
    document.documentElement.dispatchEvent(
      new MouseEvent('click', { clientX: x, clientY: y, bubbles: true, cancelable: true }),
    )

  it('passes a click that landed on <html> to the control under the pointer', () => {
    const hit = vi.fn()
    const other = vi.fn()
    button({ x: 10, y: 10, w: 50, h: 20 }, hit)
    button({ x: 200, y: 10, w: 50, h: 20 }, other)
    const stop = forwardBlockedClicks(document)
    clickRoot(30, 20)
    expect(hit).toHaveBeenCalledTimes(1)
    expect(other).not.toHaveBeenCalled()
    clickRoot(500, 500) // over nothing
    expect(hit).toHaveBeenCalledTimes(1)
    stop()
    clickRoot(30, 20)
    expect(hit).toHaveBeenCalledTimes(1)
    document.body.replaceChildren()
  })

  it('leaves clicks that already reached an element alone, and the topmost control wins', () => {
    const under = vi.fn()
    const over = vi.fn()
    button({ x: 0, y: 0, w: 100, h: 100 }, under)
    const top = button({ x: 0, y: 0, w: 100, h: 100 }, over)
    const stop = forwardBlockedClicks(document)
    top.dispatchEvent(new MouseEvent('click', { clientX: 5, clientY: 5, bubbles: true }))
    expect(over).toHaveBeenCalledTimes(1) // its own click, not a second one
    clickRoot(5, 5)
    expect(over).toHaveBeenCalledTimes(2)
    expect(under).not.toHaveBeenCalled()
    stop()
    document.body.replaceChildren()
  })
})
