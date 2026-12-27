import type { EvidenceItem, Service } from '@/types/api'

/** Median time lost per call on the way into a service, from the stored evidence item. */
export interface TimeLost {
  /** Who calls the service: the figures are over all of them together. */
  callers: string[]
  beforeMs: number
  duringMs: number
}

const record = (value: unknown): Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {}

const median = (value: unknown): number | null => {
  const ms = record(value).median
  return typeof ms === 'number' && Number.isFinite(ms) ? ms : null
}

/** The run's "time lost between caller and service" items. Older runs have none, and an unreadable one is left out. */
export function timeLostByService(items: readonly EvidenceItem[] | undefined): Map<Service, TimeLost> {
  const found = new Map<Service, TimeLost>()
  for (const { type, service, summary } of items ?? []) {
    if (type !== 'metric' || !service || !summary.text?.includes('time lost between caller and service')) continue
    const data = record(summary.data)
    const beforeMs = median(data.baseline)
    const duringMs = median(data.window)
    const callers = Array.isArray(data.callers) ? data.callers.filter((c): c is string => typeof c === 'string') : []
    if (beforeMs === null || duringMs === null || callers.length === 0) continue
    found.set(service, { callers, beforeMs, duringMs })
  }
  return found
}

/** "1.8", "214", "−3.0": one decimal below 10 ms, where it matters. */
export function shortMs(ms: number): string {
  const text = Math.abs(ms) < 9.95 ? Math.abs(ms).toFixed(1) : String(Math.round(Math.abs(ms)))
  return ms < 0 && Number(text) !== 0 ? `−${text}` : text
}
