/** What the landing page reads out of the facts of INC-0030 (inc0030.ts), rounded and shortened for display. */
import { INC30, type EvidenceId, type Source } from '@/landing/inc0030'

/** A service's 5xx alert ratio as a whole percent: 16.49 is 16. */
export function errorPercent(service: string): number {
  const alert = INC30.alerts.find((a) => a.value.service === service && a.value.ratioPercent !== null)
  if (!alert?.value.ratioPercent) throw new Error(`INC-0030 has no error ratio for ${service}`)
  return Math.round(alert.value.ratioPercent)
}

/** The new error in the shop's own words, without the log line's lead-in: "rounding error for currency USD". */
const newError = INC30.log.line.value.split(': ').slice(1).join(': ')

/** How often the new version failed, as a whole percent: 0.6533 is 65. */
const newVersionPercent = Math.round(INC30.versionSplit.newer.ratio5xx.value * 100)

export interface StoredRecord {
  /** What the card is called, and what it says before it is opened. */
  name: string
  says: string
  id: EvidenceId
  /** UTC, as stored. */
  from: string
  to: string
  service: string
  /** The record's own text, word for word, then the stored values the sentence rests on, under their own names. */
  text: string
  values: readonly string[]
}

function evidenceId(source: Source): EvidenceId {
  if (source.kind !== 'evidence') throw new Error(`${source.id} is not an evidence item`)
  return source.id
}

const { change, log, versionSplit } = INC30
const { older, newer } = versionSplit
const version = (v: typeof older | typeof newer) =>
  `${v.version.value}: requests ${v.requests.value}, ratio_5xx ${v.ratio5xx.value}`

/** The three records under "How do we know?". */
export const RECORDS: readonly StoredRecord[] = [
  {
    name: 'Update history',
    says: 'A new version of Payments went live seconds before the first alarm.',
    id: evidenceId(change.text.source),
    from: change.at.value,
    to: change.at.value,
    service: change.service.value,
    text: change.text.value,
    values: [],
  },
  {
    name: 'Error log',
    says: `A new error appeared: “${newError}”.`,
    id: evidenceId(log.text.source),
    from: log.from.value,
    to: log.to.value,
    service: log.service.value,
    text: log.text.value,
    values: [`count_window: ${log.windowCount.value}`, `count_prior_window: ${log.priorWindowCount.value}`],
  },
  {
    name: 'Side-by-side check',
    says: `The new version failed ${newVersionPercent}% of the time. The old one never did.`,
    id: evidenceId(versionSplit.text.source),
    from: versionSplit.from.value,
    to: versionSplit.to.value,
    service: versionSplit.service.value,
    text: versionSplit.text.value,
    values: [version(older), version(newer)],
  },
]

/** The page in the app that opens this evidence item. */
export const appLink = (record: StoredRecord) => `/incidents/${INC30.incident.id.value}?ev=${record.id}`
