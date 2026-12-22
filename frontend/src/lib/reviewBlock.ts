import type { HypothesisView } from '@/types/api'

/** Set on the review controls of a hypothesis (ReviewBar); the answer tile's "Review" button looks for it. */
const REVIEW_BLOCK_ATTR = 'data-review-block'

/** The review controls exist unless the server has withdrawn every verdict. */
export function hasReviewControls(hypothesis: HypothesisView): boolean {
  return hypothesis.allowed_verdicts === undefined || hypothesis.allowed_verdicts.length > 0
}

const FIRST_CONTROL =
  'input:not([disabled]), textarea:not([disabled]), select:not([disabled]), button:not([disabled]), [role="combobox"]:not([disabled])'

/** The sticky header's height (TopNav publishes it); what is left of the window is the room the block has. */
function headerHeight(): number {
  const value = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--rt-header-height'))
  return Number.isFinite(value) ? value : 56
}

/**
 * Brings the review block of `tile` into view and puts keyboard focus on its first control.
 * A block that fits below the header is centred, so its buttons are not on the window's edge; a taller one
 * has its top aligned below the header (the page's scroll padding). Focus does not scroll on its own here:
 * the scroll is this one, instant under reduced motion.
 */
export function goToReviewBlock(tile: HTMLElement | null): void {
  const block = tile?.querySelector<HTMLElement>(`[${REVIEW_BLOCK_ATTR}]`)
  if (!block) return
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const fits = block.getBoundingClientRect().height <= window.innerHeight - headerHeight()
  block.scrollIntoView({ behavior: reduced ? 'instant' : 'smooth', block: fits ? 'center' : 'start' })
  block.querySelector<HTMLElement>(FIRST_CONTROL)?.focus({ preventScroll: true })
}
