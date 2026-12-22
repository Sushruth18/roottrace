// A box that scrolls sideways is reachable and labelled by keyboard only while it really overflows
// (DESIGN.md, Long strings).
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ScrollBox } from '@/components/layout/ScrollBox'

/** jsdom has no layout: say how wide the content and the box are. */
function widths(content: number, box: number) {
  vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(content)
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(box)
}
afterEach(() => vi.restoreAllMocks())

const box = (container: HTMLElement) => container.querySelector('[data-scroll-box]') as HTMLElement

describe('a box that overflows', () => {
  it('is focusable and a labelled region', () => {
    widths(900, 300)
    render(
      <ScrollBox label="Spans">
        <table />
      </ScrollBox>,
    )
    const region = screen.getByRole('region', { name: 'Spans, scrolls sideways' })
    expect(region.getAttribute('tabindex')).toBe('0')
  })

  it("takes its name from the table's label or caption when none is given", async () => {
    widths(900, 300)
    const { rerender } = render(
      <ScrollBox>
        <table aria-label="Results by system" />
      </ScrollBox>,
    )
    expect(screen.getByRole('region', { name: 'Results by system, scrolls sideways' })).toBeTruthy()
    rerender(
      <ScrollBox>
        <table>
          <caption>Latest values</caption>
        </table>
      </ScrollBox>,
    )
    // New content is measured when the mutation observer reports it.
    expect(await screen.findByRole('region', { name: 'Latest values, scrolls sideways' })).toBeTruthy()
  })

  it('scrolls with the left and right arrows, and keeps the keys to itself', () => {
    widths(900, 300)
    const { container } = render(
      <ScrollBox label="Spans">
        <table />
      </ScrollBox>,
    )
    const el = box(container)
    const scrollBy = vi.fn()
    el.scrollBy = scrollBy as unknown as typeof el.scrollBy
    const right = fireEvent.keyDown(el, { key: 'ArrowRight' })
    const left = fireEvent.keyDown(el, { key: 'ArrowLeft' })
    expect(scrollBy.mock.calls.map((c) => c[0].left)).toEqual([40, -40])
    // fireEvent returns false when the default was prevented.
    expect(right).toBe(false)
    expect(left).toBe(false)
  })

  it('leaves modified arrows and other keys to the browser', () => {
    widths(900, 300)
    const { container } = render(
      <ScrollBox label="Spans">
        <table />
      </ScrollBox>,
    )
    const el = box(container)
    el.scrollBy = vi.fn() as unknown as typeof el.scrollBy
    expect(fireEvent.keyDown(el, { key: 'ArrowRight', altKey: true })).toBe(true)
    expect(fireEvent.keyDown(el, { key: 'ArrowDown' })).toBe(true)
    expect(el.scrollBy).not.toHaveBeenCalled()
  })
})

describe('a box that fits', () => {
  it('is not focusable, has no role and no label', () => {
    widths(300, 300)
    const { container } = render(
      <ScrollBox label="Spans">
        <table />
      </ScrollBox>,
    )
    const el = box(container)
    expect(el.hasAttribute('tabindex')).toBe(false)
    expect(el.hasAttribute('role')).toBe(false)
    expect(el.hasAttribute('aria-label')).toBe(false)
    expect(screen.queryByRole('region')).toBeNull()
  })

  it('does not take the arrows', () => {
    widths(300, 300)
    const { container } = render(
      <ScrollBox label="Spans">
        <table />
      </ScrollBox>,
    )
    expect(fireEvent.keyDown(box(container), { key: 'ArrowRight' })).toBe(true)
  })
})
