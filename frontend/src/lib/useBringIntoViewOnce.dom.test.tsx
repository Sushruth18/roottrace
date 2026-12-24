// After an approval the card brings its progress into view once (DESIGN.md, Motion), but a section that is
// already wholly on screen below the sticky header stays where it is: moving the page then has no purpose.
import { act, fireEvent, render, screen } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useBringIntoViewOnce } from '@/lib/useBringIntoViewOnce'

/** The card stand-in: its button arms the hook, as a successful approval does. */
function Card({ shown }: { shown: number }) {
  const ref = useRef<HTMLElement>(null)
  const bring = useBringIntoViewOnce(ref, shown)
  return (
    <>
      <button type="button" onClick={bring}>
        Approved
      </button>
      <section ref={ref} aria-label="Execution progress" />
    </>
  )
}

const arm = () => fireEvent.click(screen.getByRole('button', { name: 'Approved' }))

/** The section's box in the window, in px. The window is 800px tall; the header 56px. */
function sectionAt(top: number, bottom: number) {
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
    top,
    bottom,
    left: 0,
    right: 600,
    width: 600,
    height: bottom - top,
    x: 0,
    y: top,
    toJSON: () => ({}),
  })
}

let scrolled: ReturnType<typeof vi.fn>

beforeEach(() => {
  scrolled = vi.fn()
  Element.prototype.scrollIntoView = scrolled as unknown as typeof Element.prototype.scrollIntoView
  vi.stubGlobal('innerHeight', 800)
  document.documentElement.style.setProperty('--rt-header-height', '56px')
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.documentElement.style.removeProperty('--rt-header-height')
})

describe('useBringIntoViewOnce', () => {
  it('does not scroll when the whole section is already visible below the header', () => {
    sectionAt(120, 500)
    const { rerender } = render(<Card shown={0} />)
    act(arm)
    expect(scrolled).not.toHaveBeenCalled()
    // It counted as its one chance: a later change does not scroll either.
    sectionAt(900, 1200)
    rerender(<Card shown={1} />)
    expect(scrolled).not.toHaveBeenCalled()
  })

  it('scrolls when the section runs below the window', () => {
    sectionAt(600, 900)
    render(<Card shown={0} />)
    act(arm)
    expect(scrolled).toHaveBeenCalledTimes(1)
  })

  it('scrolls when the section starts under the sticky header', () => {
    sectionAt(30, 300)
    render(<Card shown={0} />)
    act(arm)
    expect(scrolled).toHaveBeenCalledTimes(1)
  })
})
