import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { listActions } from '@/lib/api'
import { queryKeys } from '@/lib/queries'

/** How long after a failed check the next one starts on its own. */
export const RECHECK_MS = 3000

/**
 * After a start that got no answer:
 *  - checking: the action may or may not have started; `failure` is why the last check failed, if it did;
 *  - checked: a check that began after the error came back, and the cache holds what it read.
 */
export type StartCheck =
  | { kind: 'none' }
  | { kind: 'checking'; failure: string | null }
  | { kind: 'checked' }

/**
 * Finds out whether a start that got no answer reached the server. Each check is a new GET, sent after
 * the error: reads already on their way are cancelled first, so a reply to one of them (which may still
 * say `approved`) can never stand in for the check. A failed check is retried every RECHECK_MS until one
 * answers, and `checkNow` starts one at once. Nothing is left running after unmount.
 */
export function useStartCheck(incidentId: string) {
  const queryClient = useQueryClient()
  const [state, setState] = useState<StartCheck>({ kind: 'none' })
  const generation = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // The retry calls the latest check through this, so the check does not refer to itself.
  const again = useRef<() => void>(() => {})

  const stop = useCallback(() => {
    generation.current += 1
    if (timer.current !== null) clearTimeout(timer.current)
    timer.current = null
  }, [])

  const check = useCallback(async () => {
    stop()
    const mine = generation.current
    const key = queryKeys.actions(incidentId)
    await queryClient.cancelQueries({ queryKey: key })
    try {
      const rows = await listActions(incidentId)
      if (mine !== generation.current) return
      queryClient.setQueryData(key, rows)
      setState({ kind: 'checked' })
    } catch (err) {
      if (mine !== generation.current) return
      const failure = err instanceof Error && err.message ? err.message : 'no answer'
      setState({ kind: 'checking', failure })
      timer.current = setTimeout(() => again.current(), RECHECK_MS)
    }
  }, [incidentId, queryClient, stop])

  useEffect(() => {
    again.current = () => void check()
  }, [check])

  /** The start got no answer: from now on the action may have started. */
  const begin = useCallback(() => {
    setState({ kind: 'checking', failure: null })
    void check()
  }, [check])

  /** A new attempt, or an answer that settles it: forget the earlier one. */
  const reset = useCallback(() => {
    stop()
    setState({ kind: 'none' })
  }, [stop])

  useEffect(() => stop, [stop])

  return { state, begin, checkNow: check, reset }
}
