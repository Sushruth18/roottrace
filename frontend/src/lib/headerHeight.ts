/**
 * Tells CSS how tall the sticky header is (it wraps on phones), so focused content and anchor targets scroll
 * clear of it. A ref callback: pass it as the header's ref.
 */
export function publishHeaderHeight(header: HTMLElement) {
  const observer = new ResizeObserver(() => {
    document.documentElement.style.setProperty('--rt-header-height', `${header.offsetHeight}px`)
  })
  observer.observe(header)
  return () => observer.disconnect()
}

/** The sticky header's height in px, as published above (56 until it has been measured). */
export function headerHeight(): number {
  const value = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--rt-header-height'))
  return Number.isFinite(value) ? value : 56
}
