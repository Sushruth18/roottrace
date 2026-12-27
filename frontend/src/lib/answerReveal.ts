/**
 * When the investigating block becomes the answer, and how (DESIGN.md, "storm to one answer").
 *
 * The change happens only after the backend's result has loaded. It is a view transition when the
 * user watched the run finish, the run produced an answer, the browser supports it and motion is
 * allowed. In every other case the swap is instant. A failed or degraded run never gets a transition.
 */

export type Reveal = 'wait' | 'instant' | 'transition'

/** Set on <html> while the transition plays; the `rt-*` view-transition names only exist then. */
export const REVEAL_CLASS = 'rt-reveal'

interface RevealInput {
  /** The backend's result for this run is loaded and finished (done, degraded or failed). */
  resultLoaded: boolean
  /** This visit saw the run in progress, so the user is watching it finish. */
  watching: boolean
  status: string
  hasAnswer: boolean
  reducedMotion: boolean
  supportsViewTransition: boolean
}

export function decideReveal(input: RevealInput): Reveal {
  if (!input.resultLoaded) return 'wait'
  if (input.status !== 'done' || !input.hasAnswer) return 'instant'
  if (!input.watching || input.reducedMotion || !input.supportsViewTransition) return 'instant'
  return 'transition'
}

export interface ViewTransitionDoc {
  documentElement: { classList: { add(name: string): void; remove(name: string): void } }
  startViewTransition?: (update: () => void) => { finished: Promise<unknown> }
}

const CLICKABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, ' +
  '[role="button"], [role="tab"], [role="link"], [role="menuitem"], [role="option"], [tabindex]:not([tabindex="-1"])'

/**
 * While a view transition plays, the browser paints snapshots in place of the page and a click lands
 * on <html>, not on the control under the pointer. This hands such a click to that control, found by
 * its box (the last one in document order is the topmost), so the transition never swallows a click.
 * Returns the function that stops it.
 */
export function forwardBlockedClicks(doc: Document): () => void {
  const onClick = (event: MouseEvent) => {
    if (event.target !== doc.documentElement) return
    let found: HTMLElement | null = null
    for (const el of doc.querySelectorAll<HTMLElement>(CLICKABLE)) {
      const box = el.getBoundingClientRect()
      if (
        box.width > 0 &&
        box.height > 0 &&
        event.clientX >= box.left &&
        event.clientX < box.right &&
        event.clientY >= box.top &&
        event.clientY < box.bottom
      ) {
        found = el
      }
    }
    if (!found) return
    event.stopPropagation()
    // Focus first: some controls (tabs) act on focus. It is the control the reader just chose.
    found.focus({ preventScroll: true })
    found.click()
  }
  doc.addEventListener('click', onClick, true)
  return () => doc.removeEventListener('click', onClick, true)
}

export function prefersReducedMotion(): boolean {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function supportsViewTransition(doc: ViewTransitionDoc = document): boolean {
  return typeof doc.startViewTransition === 'function'
}

/** Runs `update` once: inside a view transition for `transition`, plainly for `instant`. */
export function runReveal(
  update: () => void,
  mode: Reveal,
  doc: ViewTransitionDoc = document,
): void {
  if (mode === 'wait') return
  if (mode === 'instant' || !doc.startViewTransition) {
    update()
    return
  }

  let ran = false
  const once = () => {
    if (ran) return
    ran = true
    update()
  }
  const root = doc.documentElement.classList
  // The names go on before the old state is captured, and off again when the animation is over.
  root.add(REVEAL_CLASS)
  const stopForwarding =
    typeof Document !== 'undefined' && doc instanceof Document ? forwardBlockedClicks(doc) : () => {}
  const clear = () => {
    root.remove(REVEAL_CLASS)
    stopForwarding()
  }
  try {
    doc.startViewTransition(once).finished.then(clear, clear)
  } catch {
    clear()
    once()
  }
}
