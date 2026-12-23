import { PRODUCT_NAME } from '@/lib/brand'

/** "Inbox – Hypocenter". Always one string: React 19 hoists a <title> into the head only when its child is text. */
export function pageTitle(title: string): string {
  return `${title} – ${PRODUCT_NAME}`
}
