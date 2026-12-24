import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'

import { prefersReducedMotion } from '@/lib/answerReveal'
import { headerHeight } from '@/lib/headerHeight'

/** Keys that scroll the page. Pressing one means the person is moving on their own. */
const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '])

/**
 * Brings `target` into view once, after `arm()`: as soon as it is on the page (it may arrive a few reads
 * later), aligned to the top below the sticky header (the page's scroll padding is the header's height),
 * gliding unless the person prefers reduced motion. If they scroll first (wheel, touch or a scroll key),
 * it does nothing: their place wins. If the whole target is already on screen below the header, nothing
 * needs to move, so it does not scroll either. It never scrolls a second time for one arm().
 *
 * `shown` is anything that changes when the target may have appeared.
 */
export function useBringIntoViewOnce(target: RefObject<HTMLElement | null>, shown: unknown): () => void {
  const disarm = useRef<(() => void) | null>(null)
  // Bumped by arm(), so the check below runs once more after it even if nothing else changed.
  const [armedAt, setArmedAt] = useState(0)

  const stop = useCallback(() => {
    disarm.current?.()
    disarm.current = null
  }, [])

  const arm = useCallback(() => {
    stop()
    const onKey = (event: KeyboardEvent) => {
      if (SCROLL_KEYS.has(event.key) && !event.defaultPrevented) stop()
    }
    window.addEventListener('wheel', stop, { passive: true })
    window.addEventListener('touchmove', stop, { passive: true })
    window.addEventListener('keydown', onKey)
    disarm.current = () => {
      window.removeEventListener('wheel', stop)
      window.removeEventListener('touchmove', stop)
      window.removeEventListener('keydown', onKey)
    }
    setArmedAt((n) => n + 1)
  }, [stop])

  useEffect(() => {
    const element = target.current
    if (!disarm.current || !element) return
    stop()
    const box = element.getBoundingClientRect()
    if (box.top >= headerHeight() && box.bottom <= window.innerHeight) return
    element.scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'instant' : 'smooth' })
  }, [target, shown, armedAt, stop])

  useEffect(() => stop, [stop])

  return arm
}
