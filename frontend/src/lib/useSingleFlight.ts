import { useCallback, useRef } from 'react'

/**
 * Lets one call at a time through. The lock is a ref set in the same tick as the click, so a double
 * click cannot slip a second request in before React shows the button as busy.
 */
export function useSingleFlight() {
  const busy = useRef(false)
  return useCallback(async (run: () => Promise<unknown>) => {
    if (busy.current) return
    busy.current = true
    try {
      await run()
    } finally {
      busy.current = false
    }
  }, [])
}
