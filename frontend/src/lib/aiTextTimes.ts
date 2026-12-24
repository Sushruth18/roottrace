/**
 * Times inside AI-written text, shown in IST (DESIGN.md, Times). A clock the model wrote with no date is read
 * on the incident's day, so the incident page provides its first signal (`opened_at`) here, and every place
 * that shows AI-written text reads it through `useAiTimes`. Outside an incident there is no day to read
 * against: the clock is still shown in IST, without a date.
 */
import { createContext, useCallback, useContext } from 'react'

import { istTimesInText } from '@/lib/time'

/** The incident's first signal, ISO, or null. */
export const AiTextAnchor = createContext<string | null>(null)

/** Shows the UTC times in a piece of AI-written text in IST. Only the display changes, never the text. */
export function useAiTimes(): (text: string) => string {
  const anchor = useContext(AiTextAnchor)
  return useCallback((text: string) => istTimesInText(text, anchor), [anchor])
}
