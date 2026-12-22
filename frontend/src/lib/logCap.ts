/**
 * The investigation says when error log lines were capped (backend/app/ai/pack_collect.py, gaps_of):
 *   "error log lines capped at 500 for gateway, order, payment: counts are lower bounds"
 * Only then is a log count at the limit a lower bound, so only then does it read "500+".
 */
export interface LogCap {
  limit: number
  services: ReadonlySet<string>
}

const NOTE = /^error log lines capped at (\d+) for ([\w-]+(?:, [\w-]+)*): counts are lower bounds$/

export function parseLogCap(dataGaps: readonly string[] | undefined): LogCap | null {
  for (const gap of dataGaps ?? []) {
    const match = NOTE.exec(gap.trim())
    if (match) return { limit: Number(match[1]), services: new Set(match[2].split(', ')) }
  }
  return null
}

export function formatLogCount(count: number | undefined, service: string | null, cap: LogCap | null): string | undefined {
  if (count === undefined) return undefined
  const atLimit = cap !== null && service !== null && cap.services.has(service) && count >= cap.limit
  return atLimit ? `${cap.limit}+` : count.toLocaleString('en-US')
}
