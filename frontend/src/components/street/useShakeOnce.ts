import { useEffect, useState } from 'react'

/** For the whole visit: what has already shaken, as "incident service". */
const shaken = new Set<string>()

/** A building shaking for an incident. */
export const shakeKey = (incidentId: string, service: string) => `${incidentId} ${service}`

/**
 * True for a building whose incident has just appeared: it shakes once, then only leans. Coming back to the
 * Inbox does not shake it again, or open its crack again. `key` is null while the building does not shake.
 */
export function useShakeOnce(key: string | null): boolean {
  const [seen, setSeen] = useState(() => ({ key, first: key !== null && !shaken.has(key) }))
  let current = seen
  if (seen.key !== key) {
    current = { key, first: key !== null && !shaken.has(key) }
    setSeen(current)
  }
  useEffect(() => {
    if (key !== null) shaken.add(key)
  }, [key])
  return current.first
}
