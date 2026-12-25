/**
 * What a person has typed but not sent yet (a review note, a reason), by what it is about. The incident page holds
 * them, so they outlive a tab or a dialog that closes. They are gone when the page is left, and are sent nowhere.
 */
import { createContext, useCallback, useContext, useState, useSyncExternalStore } from 'react'

export interface Drafts {
  get: (key: string) => string
  set: (key: string, text: string) => void
  subscribe: (onChange: () => void) => () => void
}

export function createDrafts(): Drafts {
  const texts = new Map<string, string>()
  const listeners = new Set<() => void>()
  return {
    get: (key) => texts.get(key) ?? '',
    set: (key, text) => {
      texts.set(key, text)
      listeners.forEach((listener) => listener())
    },
    subscribe: (onChange) => {
      listeners.add(onChange)
      return () => void listeners.delete(onChange)
    },
  }
}

/** The page's drafts. Without a page around it (null), a field keeps its own text. */
export const DraftsContext = createContext<Drafts | null>(null)

/** One draft and its setter, like useState. Set it to '' once the text has been sent. */
export function useDraft(key: string): [string, (text: string) => void] {
  const [own] = useState(createDrafts)
  const drafts = useContext(DraftsContext) ?? own
  const read = () => drafts.get(key)
  const text = useSyncExternalStore(drafts.subscribe, read, read)
  const setText = useCallback((next: string) => drafts.set(key, next), [drafts, key])
  return [text, setText]
}
