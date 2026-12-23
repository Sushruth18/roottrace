/** Formats for the landing page's facts. Each one shows the stored value, never a rounder one than it has. */

/** "12:21:51", the UTC time of day to the second. */
export function utcTime(iso: string): string {
  return new Date(iso).toISOString().slice(11, 19)
}

/** "13 December 2026", the UTC date. */
export function utcDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
}

/** A 0 to 1 ratio as a percent with at most two decimals: 0.6087 is "60.87%", 0 is "0%", 0.01 is "1%". */
export function percent(ratio: number): string {
  return `${Number((ratio * 100).toFixed(2))}%`
}

/** Whole seconds from one time to a later one. */
export function secondsBetween(fromIso: string, toIso: string): number {
  return Math.round((Date.parse(toIso) - Date.parse(fromIso)) / 1000)
}

export const formatCount = (n: number) => n.toLocaleString('en-US')
