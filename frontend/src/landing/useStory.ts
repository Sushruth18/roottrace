import { useLayoutEffect, useState, useSyncExternalStore, type RefObject } from 'react'

import { STORY_LINE, STORY_QUERY } from '@/landing/story'

/**
 * The run's scroll story: whether the pinned drawing runs (a wide screen that allows motion), and which step
 * the reader is on. Scrolling stays native: there is no scroll listener at all. An IntersectionObserver on
 * the reading line reports each step as it crosses, from geometry the browser has already worked out, so
 * nothing forces a layout while the page scrolls.
 */

const media = () => (typeof matchMedia === 'function' ? matchMedia(STORY_QUERY) : null)

function subscribe(onChange: () => void) {
  const query = media()
  query?.addEventListener('change', onChange)
  return () => query?.removeEventListener('change', onChange)
}

/** True where the pinned drawing runs: 1100px and wider, with no request for reduced motion. */
export function useStoryMode(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => media()?.matches ?? false,
    () => false,
  )
}

export interface StoryStep {
  /** 0 before the first step, then 1 to 5. */
  step: number
  /** The step was jumped to (a load or a jump part-way down, or a skip past a step): show it without moving. */
  instant: boolean
}

/**
 * The step the reader is on: how many of the list's items have their top above the middle of the screen.
 * Read once before the first paint, so a page loaded part-way down shows its step at once; after that the
 * observer reports each crossing.
 */
export function useStoryStep(list: RefObject<HTMLElement | null>, enabled: boolean): StoryStep {
  const [state, setState] = useState<StoryStep>({ step: 0, instant: true })

  useLayoutEffect(() => {
    const el = list.current
    if (!enabled || !el) return
    const items = [...el.children]
    const line = () => window.innerHeight * STORY_LINE
    const passed = items.map((item) => item.getBoundingClientRect().top <= line())
    let first = true
    const update = () => {
      const next = passed.filter(Boolean).length
      const jumped = first
      first = false
      setState((prev) =>
        prev.step === next ? prev : { step: next, instant: jumped || Math.abs(next - prev.step) > 1 },
      )
    }
    update()
    if (typeof IntersectionObserver === 'undefined') return
    // The root is the top half of the screen: a step has passed the line once its top is above the bottom
    // of that root, whether it is still in it or has scrolled out of the top.
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const i = items.indexOf(entry.target)
          if (i >= 0) passed[i] = entry.boundingClientRect.top <= (entry.rootBounds?.bottom ?? line())
        }
        update()
      },
      { rootMargin: `0px 0px -${(1 - STORY_LINE) * 100}% 0px` },
    )
    for (const item of items) observer.observe(item)
    return () => observer.disconnect()
  }, [list, enabled])

  return state
}
