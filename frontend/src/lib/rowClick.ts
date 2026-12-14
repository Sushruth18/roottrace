import type { MouseEvent } from 'react'

type RowClick = Pick<
  MouseEvent,
  'button' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'altKey' | 'defaultPrevented' | 'target'
>

/** True for an unmodified left click on the row itself. Links, buttons and new-tab gestures keep their own behaviour. */
export function isPlainRowClick(event: RowClick): boolean {
  if (event.defaultPrevented || event.button !== 0) return false
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false
  return !(event.target as Element).closest('a, button')
}
