/**
 * The words of the evidence drawer (DESIGN.md, Evidence drawer), for a reader who has never seen the product.
 * Every sentence is built from the values the item carries. A missing value is left out or called "not
 * recorded"; nothing is computed or guessed. How each type is collected and checked is described as the
 * backend does it: app/telemetry/collect.py, app/ai/pack_collect.py, app/ingest/change_watcher.py and
 * app/ai/verifier.py. Change the text here when those change.
 */

import { PRODUCT_NAME } from '@/lib/brand'
import type { LogCap } from '@/lib/logCap'
import {
  changeFacts,
  formatDuration,
  formatMetricValue,
  formatNumber,
  k8sFacts,
  logFacts,
  metricFacts,
  traceFacts,
  versionFacts,
} from '@/lib/signalFacts'
import { formatIstClock, formatIstDate, formatIstDateTime, formatIstTime, istDayKey } from '@/lib/time'
import { shortMs } from '@/lib/timeLost'
import type {
  CitationVerification,
  EvidenceItem,
  EvidenceType,
  FaultCategory,
  TelemetryInfo,
} from '@/types/api'

/** A sentence in pieces: plain words, and names from telemetry, which are never translated. */
export type Rich = (string | { raw: string })[]

export const plain = (rich: Rich | string): string =>
  typeof rich === 'string' ? rich : rich.map((part) => (typeof part === 'string' ? part : part.raw)).join('')

const raw = (value: string) => ({ raw: value })

/** say`${raw(name)} changed`: pieces stay pieces, text and nested sentences are taken in as they are. */
function say(strings: TemplateStringsArray, ...values: (string | { raw: string } | Rich)[]): Rich {
  return strings
    .flatMap((text, i): Rich => {
      const value = values[i]
      return value === undefined ? [text] : [text, ...(Array.isArray(value) ? value : [value])]
    })
    .filter((part) => part !== '')
}

const sentences = (parts: (Rich | null | undefined | false)[]): Rich =>
  parts.filter((part): part is Rich => Boolean(part)).flatMap((part, i) => (i === 0 ? part : [' ', ...part]))

export const PARTS = {
  shows: 'What this shows',
  why: 'Why it matters',
  how: 'How we got it',
  check: 'How it was checked',
  limits: 'What it does not prove',
  raw: 'Raw data (times in IST)',
}

export const WORDS = {
  source: 'Source',
  window: 'Time window',
  steps: 'What was done',
  originals: 'Log lines and queries keep their original times.',
  values: 'Exact values',
  query: 'Query',
  lookup: 'Lookup, as recorded',
  copy: 'Copy query',
  copyLookup: 'Copy lookup',
  copied: 'Copied to clipboard',
  copyFailed: 'It was not copied',
  noQuery: 'No query was recorded for this item.',
  supports: 'Supports',
  against: 'Against',
  mainDiagnosis: 'the main diagnosis',
  otherCause: 'another cause',
  notCited: 'No hypothesis cites this item. It was collected, but no answer rests on it.',
  noClaim: 'No claim was recorded.',
}

// ---- Reading the item ---------------------------------------------------------------------------

type Fields = Record<string, unknown>

const isFields = (value: unknown): value is Fields =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const str = (value: unknown) => (typeof value === 'string' && value.trim() !== '' ? value : undefined)
const num = (value: unknown) => (typeof value === 'number' && Number.isFinite(value) ? value : undefined)

/** The values under summary.data, wherever they are: some sources put them in the summary itself. */
function withData(item: EvidenceItem): EvidenceItem {
  if (item.summary.data !== undefined) return item
  const { text, at, ...data } = item.summary
  return { ...item, summary: { text, at, data } }
}
const dataOf = (item: EvidenceItem): Fields => (isFields(item.summary.data) ? item.summary.data : {})

/** A time that can be read, or undefined: an unreadable one is never shown. */
const when = (value: unknown) => {
  const iso = str(value)
  return iso && !Number.isNaN(Date.parse(iso)) ? iso : undefined
}
const at = (iso: string) => ` at ${formatIstTime(iso)}`

function between(first: string | undefined, last: string | undefined): string {
  const only = first ?? last
  if (!only) return ''
  if (!first || !last || formatIstDateTime(first) === formatIstDateTime(last)) return at(only)
  return istDayKey(first) === istDayKey(last)
    ? ` from ${formatIstTime(first)} to ${formatIstTime(last)}`
    : ` from ${formatIstDateTime(first)} to ${formatIstDateTime(last)}`
}

const times = (count: number) => `${formatNumber(count)} ${count === 1 ? 'time' : 'times'}`
const serviceOf = (item: EvidenceItem) => (item.service ? raw(item.service) : 'the service')
const startCase = (rich: Rich): Rich =>
  typeof rich[0] === 'string' ? [rich[0].charAt(0).toUpperCase() + rich[0].slice(1), ...rich.slice(1)] : rich

function amount(value: number, unit: string | undefined): string {
  if (unit === 'ms') return formatDuration(value)
  if (unit === 'ratio' && value > 0 && value < 0.0001) return 'less than 0.01%'
  if (unit !== 'ratio' && value !== 0 && Math.abs(value) < 1) return [formatNumber(value, 2), unit].filter(Boolean).join(' ')
  return formatMetricValue(value, unit)
}

/** "Time lost" items are metrics in type, but come from traces and have other values. */
const isTimeLost = (item: EvidenceItem) =>
  item.type === 'metric' && (item.summary.text?.includes('time lost between caller and service') ?? false)
const isPodStatus = (item: EvidenceItem) => item.type === 'k8s_event' && dataOf(item).source === 'pod_status'

// ---- 1. What this shows -------------------------------------------------------------------------

export function whatItShows(source: EvidenceItem, cap: LogCap | null): Rich {
  const item = withData(source)
  switch (item.type) {
    case 'metric':
      return isTimeLost(item) ? timeLostShows(item) : metricShows(item)
    case 'log_cluster':
      return logShows(item, cap)
    case 'trace':
      return traceShows(item)
    case 'k8s_event':
      return isPodStatus(item) ? podStatusShows(item) : eventShows(item)
    case 'change':
      return changeShows(item)
    case 'version_split':
      return splitShows(item)
  }
}

function metricShows(item: EvidenceItem): Rich {
  const { name, unit, baseline, peak, onset } = metricFacts(item)
  const label = str(item.summary.text)
  const service = serviceOf(item)
  if (baseline === undefined && peak === undefined) {
    return label ? say`The values of ${raw(label)} were not recorded.` : say`The values of this metric were not recorded.`
  }

  const during = num(isFields(dataOf(item).window) ? (dataOf(item).window as Fields).mean : undefined)
  const changed = when(onset)
  const start = changed ? say`The change began${at(changed)}.` : say`No clear start of a change was found.`
  const noNormal = say`The normal average was not recorded.`
  const peakAfter = peak === undefined ? say`The peak was not recorded.` : say`At the peak it was ${amount(peak, unit)}.`

  if (name?.startsWith('5xx ratio')) {
    return baseline === undefined
      ? sentences([
          say`At the peak, ${amount(peak!, unit)} of requests to ${service} failed with a server error.`,
          noNormal,
          start,
        ])
      : sentences([
          say`On average, ${amount(baseline, unit)} of requests to ${service} failed with a server error before the incident.`,
          peakAfter,
          start,
        ])
  }
  if (name?.startsWith('p95 latency')) {
    return baseline === undefined
      ? sentences([say`At the peak, the slowest 5% of requests to ${service} took at least ${amount(peak!, unit)}.`, noNormal, start])
      : sentences([
          say`On average, the slowest 5% of requests to ${service} took at least ${amount(baseline, unit)} before the incident.`,
          peakAfter,
          start,
        ])
  }
  // A drop shows in the average during the incident, not in the peak.
  if (name?.startsWith('request rate') && baseline !== undefined) {
    return sentences([
      say`On average, ${service} received ${amount(baseline, undefined)} requests per second before the incident${during === undefined ? '' : ` and ${amount(during, undefined)} during it`}.`,
      peak === undefined ? say`The peak was not recorded.` : say`The peak was ${amount(peak, undefined)}.`,
      start,
    ])
  }
  const what = label ? raw(label) : 'This metric'
  return baseline === undefined
    ? sentences([say`${what} reached ${amount(peak!, unit)} at its peak.`, noNormal, start])
    : sentences([say`${what} averaged ${amount(baseline, unit)} before the incident.`, peakAfter, start])
}

function timeLostShows(item: EvidenceItem): Rich {
  const { baseline, window, callers } = dataOf(item)
  const before = num(isFields(baseline) ? baseline.median : undefined)
  const during = num(isFields(window) ? window.median : undefined)
  const names = Array.isArray(callers) ? callers.filter((name): name is string => str(name) !== undefined) : []
  const from: Rich = names.length ? say`from ${raw(names.join(' or '))} ` : []
  const call = say`A typical call ${from}to ${serviceOf(item)}`
  if (before === undefined && during === undefined) return say`${call} lost time between the two services. How much was not recorded.`
  if (before === undefined) return say`${call} lost ${shortMs(during!)} ms between the two services during the incident. The time before it was not recorded.`
  if (during === undefined) return say`${call} lost ${shortMs(before)} ms between the two services before the incident. The time during it was not recorded.`
  return say`${call} lost ${shortMs(before)} ms between the two services before the incident, and ${shortMs(during)} ms during it.`
}

const isCapped = (item: EvidenceItem, cap: LogCap | null) =>
  cap !== null && item.service !== null && cap.services.has(item.service)

function logShows(item: EvidenceItem, cap: LogCap | null): Rich {
  const { level, count, before, firstSeen } = logFacts(item)
  const what = level === 'CRITICAL' ? 'this critical error' : level === 'ERROR' ? 'this error' : 'this message'
  const logged = startCase(say`${serviceOf(item)} logged ${what}`)
  const seen = when(firstSeen)
  const least = isCapped(item, cap) ? 'at least ' : ''
  return sentences([
    count !== undefined
      ? say`${logged} ${least}${times(count)} in the incident window${before === undefined ? '' : ` and ${times(before)} before it`}.`
      : before !== undefined
        ? say`${logged} ${times(before)} before the incident window. The count inside it was not recorded.`
        : say`${logged}. How often was not recorded.`,
    seen ? say`It was first seen${at(seen)}.` : null,
  ])
}

const SLOWEST_TEXT = /largest self time (.+) \([^()]*\)$/

/** The service of a "service.operation" name, checked against the trace's own spans first. */
function spanService(item: EvidenceItem, name: string | undefined): string | undefined {
  if (!name) return undefined
  const spans = dataOf(item).spans
  const match = Array.isArray(spans)
    ? spans.find((span) => Array.isArray(span) && str(span[0]) && name === `${span[0]}.${span[1]}`)
    : undefined
  return match ? String(match[0]) : str(name.split('.')[0])
}

function traceShows(item: EvidenceItem): Rich {
  const { request, status, durationMs, kind, errorOrigin } = traceFacts(item)
  const one: Rich = request ? say`One request, ${raw(request)},` : say`One request`
  const took = durationMs === undefined ? undefined : formatDuration(durationMs)
  const code = typeof status === 'number' || /^\d+$/.test(status ?? '') ? String(status) : undefined
  const result = code ? `returned ${code}` : status === 'error' ? 'ended with an error' : undefined
  const started = when(item.summary.at) ?? when(item.ts_start)
  const deepest = spanService(item, errorOrigin)
  const slowest = spanService(item, item.summary.text?.match(SLOWEST_TEXT)?.[1])
  return sentences([
    result
      ? say`${one} ${result}${took ? ` after ${took}` : ''}.`
      : took
        ? say`${one} took ${took}. Its result was not recorded.`
        : say`${one} was recorded, without its result or time.`,
    started ? say`It started${at(started)}.` : null,
    deepest
      ? say`The deepest error was in ${raw(deepest)}.`
      : kind === 'error'
        ? say`Where the deepest error was is not recorded.`
        : slowest
          ? say`Most of the time was spent in ${raw(slowest)}.`
          : null,
  ])
}

const REASON_TEXT = /^(.+?) on \S/

const reasonOf = (item: EvidenceItem) => str(dataOf(item).reason) ?? str(item.summary.text?.match(REASON_TEXT)?.[1])

function eventShows(item: EvidenceItem): Rich {
  const { object, count, firstAt, lastAt } = k8sFacts(item)
  const reason = reasonOf(item)
  const often = count === undefined ? '' : count === 1 ? ' once' : ` ${times(count)}`
  const span = between(when(firstAt) ?? when(item.summary.at) ?? when(item.ts_start), when(lastAt) ?? when(item.ts_end))
  return say`Kubernetes reported ${reason ? say`"${raw(reason)}"` : 'an event'}${object ? say` on ${raw(object)}` : ''}${often}${span ? `,${span}` : ''}.`
}

function podStatusShows(item: EvidenceItem): Rich {
  const data = dataOf(item)
  const object = str(data.object)
  const reason = reasonOf(item)
  const code = num(data.exit_code)
  const restarts = num(data.restart_count)
  const stopped = when(data.last_at)
  const status = say`The status of ${object ? raw(object) : 'a pod'}`
  return sentences([
    reason ? say`${status} showed "${raw(reason)}".` : say`${status} was read, but its reason was not recorded.`,
    stopped
      ? say`It last stopped${at(stopped)}${code === undefined ? '' : `, with exit code ${code}`}.`
      : code === undefined
        ? null
        : say`Its last exit code was ${String(code)}.`,
    restarts === undefined ? null : say`It has restarted ${times(restarts)}.`,
  ])
}

/** The tag of an image, which is its version; the whole name when it has none. */
function versionOf(image: string): string {
  const last = image.slice(image.lastIndexOf('/') + 1)
  return last.includes(':') ? last.slice(last.indexOf(':') + 1) : image
}

const isHidden = (value: string | undefined) => value?.startsWith('[REDACTED') ?? false

function settingShows([key, value]: [string, unknown]): Rich {
  const name = raw(key.replace(/^env\./, ''))
  const from = isFields(value) ? str(value.from) : undefined
  const to = isFields(value) ? str(value.to) : undefined
  if (isHidden(from) || isHidden(to)) return say`${name} changed, values hidden`
  if (from && to) return say`${name} went from ${raw(from)} to ${raw(to)}`
  if (to) return say`${name} is now ${raw(to)}, earlier value not recorded`
  if (from) return say`${name} was ${raw(from)}, new value not recorded`
  return say`${name} changed, values not recorded`
}

const MOST_SETTINGS = 3

function settingsShow(keys: [string, unknown][]): Rich {
  const shown = keys.slice(0, MOST_SETTINGS).flatMap((key, i): Rich => (i === 0 ? settingShows(key) : ['; ', ...settingShows(key)]))
  const more = keys.length - MOST_SETTINGS
  return more > 0 ? say`${shown}; and ${String(more)} more` : shown
}

function changeShows(item: EvidenceItem): Rich {
  const { kind, object, from, to } = changeFacts(item)
  const data = dataOf(item)
  const keys = isFields(data.keys) ? Object.entries(data.keys) : []
  const what = object ? raw(object) : item.service ? raw(item.service) : 'something'
  const time = when(item.summary.at) ?? when(item.ts_start)
  const then = time ? at(time) : ''
  const noTime = time ? null : say`The time was not recorded.`
  const subject = startCase(say`${what}`)

  if (kind === 'scale') {
    const replicas = data.keys && isFields(data.keys) ? (data.keys['spec.replicas'] ?? data.keys.replicas) : undefined
    const count = (value: unknown) => str(value) ?? (num(value) === undefined ? undefined : String(value))
    const old = isFields(replicas) ? count(replicas.from) : undefined
    const now = isFields(replicas) ? count(replicas.to) : undefined
    return sentences([
      old && now
        ? say`${subject} went from ${old} to ${now} copies${then}.`
        : say`The number of copies of ${what} changed${then}. The numbers were not recorded.`,
      noTime,
    ])
  }
  if (kind === 'restart') return sentences([say`${subject} was restarted${then}.`, noTime])

  if ((from || to) && from !== to) {
    return sentences([
      from && to
        ? say`${subject} went from ${raw(versionOf(from))} to ${raw(versionOf(to))}${then}.`
        : to
          ? say`${subject} went to ${raw(versionOf(to))}${then}. The earlier version was not recorded.`
          : say`${subject} went from ${raw(versionOf(from!))} to another version${then}. The new version was not recorded.`,
      keys.length ? say`Settings changed too: ${settingsShow(keys)}.` : null,
      noTime,
    ])
  }
  if (keys.length) return sentences([say`Settings changed in ${what}${then}: ${settingsShow(keys)}.`, noTime])
  return sentences([say`${subject} changed${then}. What changed was not recorded.`, noTime])
}

function splitShows(item: EvidenceItem): Rich {
  const versions = versionFacts(item)
  if (versions.length === 0) return say`The figures for each version were not recorded.`
  return sentences(
    versions.map(({ version, requests, ratio5xx }) => {
      const name = say`Version ${raw(version)}`
      const count = requests === undefined ? undefined : `${formatNumber(requests)} ${requests === 1 ? 'request' : 'requests'}`
      if (ratio5xx === undefined) {
        return count ? say`${name} had ${count}, failure rate not recorded.` : say`${name} has no figures recorded.`
      }
      return say`${name} failed ${amount(ratio5xx, 'ratio')} of ${count ?? 'its requests, number not recorded'}.`
    }),
  )
}

/** The message itself, as logged or reported, shown under the sentence. */
export function quoteOf(source: EvidenceItem): string | undefined {
  const item = withData(source)
  if (item.type === 'log_cluster') return str(logFacts(item).template)
  if (item.type === 'k8s_event') return str(k8sFacts(item).message)
  return undefined
}

// ---- 2. Why it matters --------------------------------------------------------------------------

/**
 * Who wrote a claim. The API does not say, so only what is certain is said: a fixed check writes claims
 * against an answer, and the one in favour of it that rests on a version split.
 */
export function authorOf(contradicts: boolean, type: EvidenceType, model: string | null | undefined): string {
  if (contradicts || type === 'version_split') return 'Written by the AI or by a fixed check'
  return model ? `AI-written, by ${model}` : 'AI-written, model not recorded'
}

// ---- 3. How we got it ---------------------------------------------------------------------------

export interface HowWeGotIt {
  source: string
  window: string
  steps: string
}

function sourceOf(item: EvidenceItem): string {
  if (isTimeLost(item)) return 'Jaeger, which records the path of single requests.'
  switch (item.type) {
    case 'metric':
      return 'Prometheus, which stores measurements over time.'
    case 'log_cluster':
      return 'Loki, which stores the log lines of the services.'
    case 'trace':
      return 'Jaeger, which records the path of single requests.'
    case 'k8s_event':
      return 'The Kubernetes API of the cluster the services run in.'
    case 'change':
      return `The change watcher of ${PRODUCT_NAME}, which follows Kubernetes and records each change.`
    case 'version_split':
      return 'Prometheus, which stores measurements over time.'
  }
}

function stepsOf(item: EvidenceItem, cap: LogCap | null): string {
  if (isTimeLost(item)) {
    return 'For each call, the time the called service worked was taken away from the time the caller waited. The rest was lost between them. The figures are the middle value (median) of the sampled calls.'
  }
  switch (item.type) {
    case 'metric':
      return 'One value was read for each minute. The normal average comes from the time before the incident window, usually 30 minutes. The peak is the highest value after that. The change began at the first of two minutes in a row that were far from normal.'
    case 'log_cluster':
      return `Error and critical lines were read, oldest first, up to a limit for each service. Numbers and long IDs were replaced by <*>, then equal lines were counted together.${
        isCapped(item, cap) ? ` This service reached the limit of ${formatNumber(cap!.limit)} lines, so the count is a minimum.` : ''
      }`
    case 'trace':
      return `A few failed and a few slow requests were picked. ${
        dataOf(item).kind === 'slow'
          ? 'This one was cut down to its slowest path through the services.'
          : dataOf(item).kind === 'error'
            ? 'This one was cut down to the path from the first service to the deepest error.'
            : 'This one was cut down to one path through the services.'
      }`
    case 'k8s_event':
      return isPodStatus(item)
        ? 'The current status of the pod was read when the data was collected. This is a status, not an event, so only the latest stop is known.'
        : 'Events in the time window were read. Those with the same reason on the same object were counted together.'
    case 'change':
      return 'Each new state was compared with the one before it, and the difference was recorded. The time is when the change was seen, or when Kubernetes says it happened. Setting values that may be private are hidden.'
    case 'version_split':
      return 'The service ran more than one version, so its requests were counted for each version over the whole time window. A failed request is one that ended with a server error (5xx).'
  }
}

export function howWeGotIt(
  source: EvidenceItem,
  telemetry: TelemetryInfo | null | undefined,
  cap: LogCap | null,
): HowWeGotIt {
  const item = withData(source)
  const start = when(telemetry?.window_start)
  const end = when(telemetry?.window_end)
  const captured = when(telemetry?.captured_at)
  const read =
    telemetry?.source === 'live'
      ? ' Read live.'
      : telemetry?.source === 'bundle'
        ? captured
          ? ` Read from a recording made at ${formatIstDateTime(captured)}.`
          : ' Read from a recording.'
        : ''
  return {
    source: sourceOf(item) + read,
    window:
      !start || !end
        ? 'not recorded'
        : istDayKey(start) === istDayKey(end)
          ? `${formatIstDate(start)}, ${formatIstClock(start)} to ${formatIstTime(end)}`
          : `${formatIstDateTime(start)} to ${formatIstDateTime(end)}`,
    steps: stepsOf(item, cap),
  }
}

// ---- 4. How it was checked ----------------------------------------------------------------------

export interface CheckedCitation {
  verification: CitationVerification
  contradicts: boolean
  category: FaultCategory
}

/** Answers the verifier asks no type of evidence for (verifier.py, V2_RULES). */
const NEEDS_NO_TYPE: readonly FaultCategory[] = ['no_clear_fault', 'unknown']

/** What the verifier did for one citation, or for an item nothing cites (null). */
export function checkOf(citation: CheckedCitation | null): { label: string; text: string } {
  if (!citation) return { label: 'Not checked', text: 'No hypothesis cites this item, so no check was made.' }
  const notRead = 'The sentence itself was not checked.'
  if (citation.verification === 'unverified') {
    return {
      label: 'Not verified',
      text: citation.contradicts
        ? `The item exists, but it is not from the suspected service or a service with symptoms, so it was not counted against the answer. ${notRead}`
        : `The item exists, but the check did not support using it: the evidence for this answer has no type that fits the suspected cause. ${notRead}`,
    }
  }
  if (citation.verification === 'contradicted' || citation.contradicts) {
    return {
      label: 'Counted against the answer',
      text: `The item exists, and a fixed check counted it against the answer. Either the check found the conflict itself, or the AI named it and the check confirmed that it concerns a service involved. ${notRead}`,
    }
  }
  return {
    label: 'Verified',
    text: NEEDS_NO_TYPE.includes(citation.category)
      ? `The cited item exists. This kind of answer needs no particular type of evidence. ${notRead}`
      : `The cited item exists, and the evidence for this answer includes a type that fits the suspected cause. ${notRead}`,
  }
}

// ---- 5. What it does not prove ------------------------------------------------------------------

export const NOT_PROOF: Record<EvidenceType, string> = {
  metric: 'It shows when a number moved, not why.',
  log_cluster: 'A repeated error can be a symptom of a failure in another service.',
  trace: 'It is one request, not how all requests behaved.',
  k8s_event: 'It shows what Kubernetes reported, not what caused it.',
  change: 'Happening just before a failure does not make it the cause.',
  version_split: 'The versions may have served different requests, or run at different times.',
}

export const notProvenBy = (item: EvidenceItem): string =>
  isTimeLost(item) ? 'It shows where time was lost, not why.' : NOT_PROOF[item.type]

// ---- 6. Raw data --------------------------------------------------------------------------------

/** PromQL and LogQL can be run as they are; every other query only describes what was looked up. */
export const isRunnable = (item: EvidenceItem): boolean =>
  item.type === 'log_cluster' || (item.type === 'metric' && !isTimeLost(item))
