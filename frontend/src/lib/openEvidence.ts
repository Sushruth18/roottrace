/** Which evidence item the drawer is open on, so its chips and rows can show it. */

import { createContext, useContext } from 'react'

import type { CitationVerification } from '@/types/api'

export const DRAWER_ID = 'evidence-drawer'

/** The opener is the element that gets focus back when the drawer closes. */
export type SelectEvidence = (
  evidenceId: string,
  verification?: CitationVerification,
  opener?: HTMLElement,
) => void

export const OpenEvidenceContext = createContext<string | null>(null)

/** The attributes of a chip or row that opens this item. */
export function useEvidenceTrigger(evidenceId: string) {
  const expanded = useContext(OpenEvidenceContext) === evidenceId
  return { 'aria-expanded': expanded, 'aria-controls': expanded ? DRAWER_ID : undefined }
}

/**
 * Focus goes back to the opener. If it has left the page (a collapsed row, another tab), it goes to the
 * evidence table's heading, and on a tab without that table, to the selected tab.
 */
export function returnFocus(opener: HTMLElement | null) {
  // checkVisibility is missing in Safari before 17.4 (and in jsdom); there, a connected opener counts as visible.
  if (opener?.isConnected && (opener.checkVisibility?.() ?? true)) {
    opener.focus()
    return
  }
  const heading = document.querySelector<HTMLElement>('[data-evidence-heading]')
  if (heading) {
    heading.setAttribute('tabindex', '-1')
    heading.addEventListener('blur', () => heading.removeAttribute('tabindex'), { once: true })
    heading.focus()
    return
  }
  document.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.focus()
}
