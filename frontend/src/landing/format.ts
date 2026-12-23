/** Formats for the landing page's facts. Each one shows the stored value, never a rounder one than it has.
 * Times use the app's own formatters in lib/time: IST, like the rest of the site. */

/** A 0 to 1 ratio as a percent with at most two decimals: 0.6087 is "60.87%", 0 is "0%", 0.01 is "1%". */
export function percent(ratio: number): string {
  return `${Number((ratio * 100).toFixed(2))}%`
}

export const formatCount = (n: number) => n.toLocaleString('en-US')
