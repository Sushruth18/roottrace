/**
 * For a control that goes away once it was used: the browser drops its focus to <body>, and a keyboard user starts
 * again from the top. This hands focus on, unless the person has moved it somewhere themselves.
 */
export function takeFocusIfLost(target: HTMLElement | null): void {
  const active = document.activeElement
  if (active === null || active === document.body) target?.focus({ preventScroll: true })
}
