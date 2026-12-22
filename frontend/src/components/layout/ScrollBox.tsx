/**
 * A box whose content may scroll sideways (DESIGN.md, Long strings). While it really overflows it is a
 * focusable, labelled region, and the left and right arrows scroll it; while it fits it is a plain div.
 */
import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

/** About what a browser scrolls for one arrow press. */
const STEP_PX = 40

/** Controls that use the arrows themselves. */
const OWNS_ARROWS = 'input, textarea, select, [contenteditable=""], [contenteditable="true"], [role="slider"], [role="combobox"], [role="listbox"], [role="menu"], [role="tablist"]'

function nameFromTable(box: HTMLElement): string | null {
  const table = box.querySelector('table')
  const label = table?.getAttribute('aria-label')?.trim()
  if (label) return label
  const caption = table?.querySelector('caption')?.textContent?.trim()
  return caption || null
}

export function ScrollBox({
  label,
  className,
  children,
}: {
  /** What the box holds, as a short name. Without it, the table's label or caption is used. */
  label?: string
  className?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [overflows, setOverflows] = useState(false)
  const [name, setName] = useState<string | null>(label ?? null)

  useLayoutEffect(() => {
    const box = ref.current
    if (!box) return
    const measure = () => {
      setOverflows(box.scrollWidth > box.clientWidth + 1)
      setName(label ?? nameFromTable(box))
    }
    measure()
    // A resize, or new content (filters, another item) that changes the width without one.
    const resized = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    resized?.observe(box)
    if (box.firstElementChild) resized?.observe(box.firstElementChild)
    const changed = typeof MutationObserver === 'undefined' ? null : new MutationObserver(measure)
    changed?.observe(box, { childList: true, subtree: true, characterData: true, attributeFilter: ['aria-label'] })
    return () => {
      resized?.disconnect()
      changed?.disconnect()
    }
  }, [label])

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!overflows || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    if (event.target instanceof Element && event.target.closest(OWNS_ARROWS)) return
    const box = event.currentTarget
    const left = event.key === 'ArrowLeft' ? -STEP_PX : STEP_PX
    const reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
    // Prevented, so an enclosing handler (the evidence drawer's previous and next) leaves it alone.
    event.preventDefault()
    if (typeof box.scrollBy === 'function') box.scrollBy({ left, behavior: reduced ? 'instant' : 'smooth' })
    else box.scrollLeft += left
  }

  return (
    <div
      ref={ref}
      data-scroll-box=""
      data-overflows={overflows ? '' : undefined}
      tabIndex={overflows ? 0 : undefined}
      role={overflows ? 'region' : undefined}
      aria-label={overflows ? `${name ?? 'Table'}, scrolls sideways` : undefined}
      onKeyDown={onKeyDown}
      className={cn('overflow-x-auto overscroll-x-contain', className)}
    >
      {children}
    </div>
  )
}
