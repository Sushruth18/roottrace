/**
 * Lets the skip link move focus to the page body without making the body focusable for good:
 * a permanently focusable body takes focus on a mouse click, and the next key press rings the whole page.
 */
export function focusableUntilBlur(target: HTMLElement): void {
  target.setAttribute('tabindex', '-1')
  target.addEventListener('blur', () => target.removeAttribute('tabindex'), { once: true })
}
