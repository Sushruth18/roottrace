/**
 * What each kind of evidence item says for its Signals row. Everything here is read from the item as the
 * API sends it (summary.data); nothing is computed. A value the item does not carry is left out.
 *
 * Three values are read from text or position, not from a field of their own:
 *  - a log template, from the item's text ("New template '...'"),
 *  - a trace's request, status and duration, from its first span (the root),
 *  - a trace's error origin, from the span marked as it, or the backend's own sentence
 *    ("deepest error span is payment.POST /charge").
 * and one is trimmed for display: a metric's name loses the service it starts with.
 */

import type { EvidenceItem } from '@/types/api'

type Fields = Record<string, unknown>

const isFields = (value: unknown): value is Fields =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const num = (value: unknown): number | undefined =>
  typeof value === 'number' && Number.isFinite(value) ? value : undefined

const str = (value: unknown): string | undefined =>
  typeof value === 'string' && value !== '' ? value : undefined

/** summary.data, which the live API nests the values under. */
function dataOf(item: EvidenceItem): Fields {
  const data = item.summary.data
  return isFields(data) ? data : {}
}

const textOf = (item: EvidenceItem) => str(item.summary.text)

/** Drops the keys whose value is undefined, so "left out" means absent. */
function defined<T extends Record<string, unknown>>(facts: T): T {
  return Object.fromEntries(Object.entries(facts).filter(([, value]) => value !== undefined)) as T
}

// ---- Metrics ------------------------------------------------------------------------------------

export interface MetricFacts {
  name?: string
  unit?: string
  /** The mean over the baseline window, as the backend gives it. */
  baseline?: number
  /** The highest value in the incident window, as the backend gives it. */
  peak?: number
  onset?: string
  /** The backend's score of how far the window sits from its baseline. */
  z?: number
}

export function metricFacts(item: EvidenceItem): MetricFacts {
  const data = dataOf(item)
  const text = textOf(item)
  const prefix = item.service ? `${item.service} ` : null
  return defined({
    name: text && prefix && text.startsWith(prefix) ? text.slice(prefix.length) : text,
    unit: str(data.unit),
    baseline: isFields(data.baseline) ? num(data.baseline.mean) : undefined,
    peak: isFields(data.window) ? num(data.window.max) : undefined,
    onset: str(data.onset),
    z: num(data.z),
  })
}

// ---- Log clusters -------------------------------------------------------------------------------

export interface LogFacts {
  template?: string
  level?: string
  count?: number
  before?: number
  firstSeen?: string
  isNew?: boolean
}

const TEMPLATE_TEXT = /^(?:New )?[Tt]emplate '(.*)'$/

export function logFacts(item: EvidenceItem): LogFacts {
  const data = dataOf(item)
  return defined({
    template: textOf(item)?.match(TEMPLATE_TEXT)?.[1],
    level: str(data.level),
    count: num(data.count_window),
    before: num(data.count_prior_window),
    firstSeen: str(data.first_seen),
    isNew: typeof data.is_new === 'boolean' ? data.is_new : undefined,
  })
}

// ---- Traces -------------------------------------------------------------------------------------

export interface TraceFacts {
  request?: string
  kind?: string
  status?: string | number
  durationMs?: number
  errorOrigin?: string
}

const ERROR_ORIGIN_TEXT = /deepest error span is (.+?)\s*$/

export function traceFacts(item: EvidenceItem): TraceFacts {
  const data = dataOf(item)
  const spans = Array.isArray(data.spans) ? data.spans.filter(Array.isArray) : []
  const [, rootOperation, rootStatus, rootAttrs] = spans[0] ?? []
  const marked = spans.find(([, , , attrs]) => isFields(attrs) && attrs.error_origin === true)
  return defined({
    request: str(rootOperation),
    kind: str(data.kind),
    status: typeof rootStatus === 'number' || typeof rootStatus === 'string' ? rootStatus : undefined,
    durationMs: isFields(rootAttrs) ? num(rootAttrs.duration_ms) : undefined,
    errorOrigin: marked ? `${marked[0]}.${marked[1]}` : textOf(item)?.match(ERROR_ORIGIN_TEXT)?.[1],
  })
}

// ---- Kubernetes events --------------------------------------------------------------------------

export interface K8sFacts {
  object?: string
  count?: number
  firstAt?: string
  lastAt?: string
  message?: string
}

export function k8sFacts(item: EvidenceItem): K8sFacts {
  const data = dataOf(item)
  return defined({
    object: str(data.object),
    count: num(data.count),
    firstAt: str(data.first_at),
    lastAt: str(data.last_at),
    message: str(data.last_message),
  })
}

// ---- Changes and version splits -----------------------------------------------------------------

export interface ChangeFacts {
  kind?: string
  object?: string
  from?: string
  to?: string
  revision?: number
  commit?: string
}

export function changeFacts(item: EvidenceItem): ChangeFacts {
  const data = dataOf(item)
  return defined({
    kind: str(data.kind),
    object: str(data.object),
    from: str(data.from),
    to: str(data.to),
    revision: num(data.revision),
    commit: str(data.commit),
  })
}

export interface VersionFacts {
  version: string
  requests?: number
  ratio5xx?: number
}

/** One line per version. The keys of summary.data are the versions. */
export function versionFacts(item: EvidenceItem): VersionFacts[] {
  return Object.entries(dataOf(item))
    .filter((entry): entry is [string, Fields] => isFields(entry[1]))
    .map(([version, figures]) => defined({ version, requests: num(figures.requests), ratio5xx: num(figures.ratio_5xx) }))
}

// ---- Display ------------------------------------------------------------------------------------

/** A metric value in its unit: a ratio as a percent, anything else with the unit the backend named. */
export function formatMetricValue(value: number, unit: string | undefined): string {
  if (unit === 'ratio') return `${formatNumber(value * 100, value !== 0 && Math.abs(value) < 0.01 ? 2 : 1)}%`
  const digits = Math.abs(value) >= 100 ? 0 : 1
  return unit ? `${formatNumber(value, digits)} ${unit}` : formatNumber(value, digits)
}

export function formatDuration(ms: number): string {
  return ms < 1000 ? `${formatNumber(ms, 0)} ms` : `${formatNumber(ms / 1000, 2)} s`
}

export function formatNumber(value: number, maxDigits = 0): string {
  return value.toLocaleString('en-US', { maximumFractionDigits: maxDigits })
}
