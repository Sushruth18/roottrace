import { useCallback, useEffect, useRef } from 'react'

import { isConfirmedByRemediation } from '@/lib/actionState'
import type { ActionRecord } from '@/types/api'

export interface FreshFixes {
  /** This visit saw the action before it was verified, and has not shown the shop being mended for it yet. */
  isFresh: (actionId: string) => boolean
  /** The mending has been shown: it plays once. */
  shown: (actionId: string) => void
}

/** Which fixes were verified while the page was open. One that was verified before is never fresh. */
export function useFreshFixes(actions: readonly ActionRecord[] | null | undefined): FreshFixes {
  const watched = useRef(new Set<string>())
  useEffect(() => {
    for (const action of actions ?? []) if (!isConfirmedByRemediation(action)) watched.current.add(action.id)
  }, [actions])
  const isFresh = useCallback((id: string) => watched.current.has(id), [])
  const shown = useCallback((id: string) => void watched.current.delete(id), [])
  return { isFresh, shown }
}
