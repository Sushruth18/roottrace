/** What the landing page reads out of the facts of INC-0017 (inc0017.ts), rounded and shortened for display. */
import { INC17, type EvidenceId, type Source } from '@/landing/inc0017'

/** A service's 5xx alert ratio as a whole percent: 14.84 is 15. */
export function errorPercent(service: string): number {
  const alert = INC17.alerts.find((a) => a.value.service === service && a.value.ratioPercent !== null)
  if (!alert?.value.ratioPercent) throw new Error(`INC-0017 has no error ratio for ${service}`)
  return Math.round(alert.value.ratioPercent)
}

/** The page in the app that opens the evidence item a fact came from. */
export function evidenceLink(source: Source): string {
  if (source.kind !== 'evidence') throw new Error(`${source.id} is not an evidence item`)
  const id: EvidenceId = source.id
  return `/incidents/${INC17.incident.id.value}?ev=${id}`
}

/** The new error in the shop's own words, without the log line's lead-in: "rounding error for currency USD". */
export const newError = INC17.log.line.value.split(': ').slice(1).join(': ')

/** How often the new version failed, as a whole percent: 0.6087 is 61. */
export const newVersionPercent = Math.round(INC17.versionSplit.newer.ratio5xx.value * 100)
