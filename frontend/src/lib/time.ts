/**
 * Every time the site shows is in IST (Asia/Kolkata), whatever the computer's own zone is (DESIGN.md, Times).
 * The API stores and sends UTC; only what is shown changes. Payloads, queries, log lines and hashes are shown
 * as stored; the evidence drawer's timestamp fields are shown in IST, with the stored value on hover.
 */

export const DISPLAY_TIME_ZONE = 'Asia/Kolkata'
export const ZONE_LABEL = 'IST'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// Numeric parts only, so the words never depend on the browser's locale data ("Sep", not "Sept").
const PARTS = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
})

interface Wall {
  year: number
  month: number // 1 to 12
  day: number
  hour: string
  minute: string
  second: string
}

function wallClock(ms: number): Wall {
  const get = (parts: Intl.DateTimeFormatPart[], type: string) => parts.find((p) => p.type === type)?.value ?? ''
  const parts = PARTS.formatToParts(ms)
  return {
    year: Number(get(parts, 'year')),
    month: Number(get(parts, 'month')),
    day: Number(get(parts, 'day')),
    hour: get(parts, 'hour'),
    minute: get(parts, 'minute'),
    second: get(parts, 'second'),
  }
}

// A date and time with no offset is UTC, as in the backend; JavaScript alone would read it as local time.
const NO_OFFSET = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/

/** Milliseconds since the epoch, or NaN. */
function parse(iso: string): number {
  const text = iso.trim()
  return Date.parse(NO_OFFSET.test(text) ? `${text}Z` : text)
}

function withTime(iso: string | null | undefined, empty: string, show: (wall: Wall) => string): string {
  if (!iso) return empty
  const ms = parse(iso)
  return Number.isNaN(ms) ? iso : show(wallClock(ms))
}

const date = (w: Wall) => `${w.day} ${MONTHS[w.month - 1]} ${w.year}`
const clock = (w: Wall, seconds = true) => (seconds ? `${w.hour}:${w.minute}:${w.second}` : `${w.hour}:${w.minute}`)

/** "23 Dec 2026, 21:00:38 IST": the one way the site writes a moment. */
export function formatIstDateTime(iso: string | null | undefined, empty = '—'): string {
  return withTime(iso, empty, (w) => `${date(w)}, ${clock(w)} ${ZONE_LABEL}`)
}

/** "23 Dec 2026, 21:00", to the minute: write IST after it, or in the column's heading. */
export function formatIstMinute(iso: string | null | undefined, empty = '—'): string {
  return withTime(iso, empty, (w) => `${date(w)}, ${clock(w, false)}`)
}

/** "21:00:38 IST", where the date is clear from what is around it. */
export function formatIstTime(iso: string | null | undefined, empty = '—'): string {
  return withTime(iso, empty, (w) => `${clock(w)} ${ZONE_LABEL}`)
}

/** "21:00:38", only under a heading or note that says the times are IST. */
export function formatIstClock(iso: string | null | undefined, empty = '—'): string {
  return withTime(iso, empty, (w) => clock(w))
}

/** "23 Dec 2026", the IST date. */
export function formatIstDate(iso: string | null | undefined, empty = '—'): string {
  return withTime(iso, empty, date)
}

/** "2026-12-23", the IST day, for telling days apart. */
export function istDayKey(iso: string): string {
  return withTime(iso, '', (w) => `${w.year}-${String(w.month).padStart(2, '0')}-${String(w.day).padStart(2, '0')}`)
}

/** "17:51:51 – 17:52:50", or one clock when the two match or one is missing, for a table headed IST. */
export function formatIstWindow(start: string | null | undefined, end: string | null | undefined): string {
  const s = start ? formatIstClock(start) : null
  const e = end ? formatIstClock(end) : null
  if (s && e && s !== e) return `${s} – ${e}`
  return s ?? e ?? '—'
}

// ---- What a person types: IST in, UTC out --------------------------------------------------------

const TYPED = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?$/

/** How far IST is ahead of UTC at that moment, in milliseconds. */
function offsetMs(ms: number): number {
  const w = wallClock(ms)
  const asUtc = Date.UTC(w.year, w.month - 1, w.day, Number(w.hour), Number(w.minute), Number(w.second))
  return asUtc - Math.floor(ms / 1000) * 1000
}

/**
 * A date or date and time typed in IST ("2026-12-23", "2026-12-23T13:00") as the UTC instant the API takes
 * ("2026-12-22T18:30:00Z", "2026-12-23T07:30:00Z"). A value with its own zone, or one that is not a date, is
 * returned as typed, so the API can say what is wrong with it.
 */
export function istInputToUtc(value: string): string {
  const text = value.trim()
  const m = TYPED.exec(text)
  if (!m) return value
  const [year, month, day, hour, minute, second] = m.slice(1).map((part) => Number(part ?? 0))
  const wall = Date.UTC(year, month - 1, day, hour, minute, second)
  const check = new Date(wall)
  if (
    check.getUTCFullYear() !== year ||
    check.getUTCMonth() !== month - 1 ||
    check.getUTCDate() !== day ||
    check.getUTCHours() !== hour ||
    check.getUTCMinutes() !== minute ||
    check.getUTCSeconds() !== second
  ) {
    return value
  }
  return new Date(wall - offsetMs(wall)).toISOString().replace('.000Z', 'Z')
}

// ---- Times inside AI-written text ----------------------------------------------------------------

const CLOCK = String.raw`(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?`
const UTC_MARK = String.raw`\s?(?:Z|UTC|GMT)(?![A-Za-z0-9])`
// A zone other than UTC by its abbreviation (IST, PST, CET, BST): a time that names one is left alone.
const OTHER_ZONE = String.raw`\s?[A-Z]{1,4}T(?![A-Za-z0-9])`
// 2026-12-13T12:21:51Z, 2026-12-13 12:21:51 UTC, 2026-12-13T20:21:51+08:00, 2026-12-13T12:21:51 (UTC)
const STAMP = new RegExp(
  String.raw`(?<![\d-])(\d{4}-\d{2}-\d{2})[T ]${CLOCK}(?:(${UTC_MARK})|([+-]\d{2}:?\d{2})(?![\d:])|(${OTHER_ZONE}))?(?![\d:]|\.\d)`,
  'g',
)
// 12:21–12:25Z, 12:21:51 to 12:22:23 UTC
const RANGE = new RegExp(String.raw`(?<![\d:.])${CLOCK}(\s*(?:–|—|-|to)\s*)${CLOCK}${UTC_MARK}`, 'g')
// 12:21:51Z, 12:22 UTC
const BARE = new RegExp(String.raw`(?<![\d:.])${CLOCK}${UTC_MARK}`, 'g')

// A clock with no zone: a two-digit hour, not part of an address, port, version, offset or longer number,
// not a duration (after "took", "for", "lasted" and the like, or before a unit) and not a 12-hour time.
const CLOCK_2 = String.raw`(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?`
const NOT_BEFORE = String.raw`(?<![\w:./+]|[\dA-Z]-)(?<!\b(?:for|took|lasted|lasting|elapsed|duration|uptime|runtime|spent)\s+)`
const SEP = String.raw`\s*(?:–|—|-|to)\s*`
const NOT_AFTER = String.raw`(?![\d:]|\.\d|${UTC_MARK}|${OTHER_ZONE}|\s?[+-]\d{2}:?\d{2}|\s?[aApP]\.?[mM]\.?(?![A-Za-z])|\s?(?:h|hrs?|hours?|mins?|minutes?|s|secs?|seconds?)(?![A-Za-z]))`
const RANGE_NO_ZONE = new RegExp(String.raw`${NOT_BEFORE}${CLOCK_2}(${SEP})${CLOCK_2}${NOT_AFTER}`, 'g')
// The first clock of a range already shown in IST ("17:51–17:55 IST") is not a clock of its own.
const BARE_NO_ZONE = new RegExp(String.raw`${NOT_BEFORE}${CLOCK_2}${NOT_AFTER}(?!${SEP}\d{1,2}:\d{2})`, 'g')
// A date the text gives itself ("On 2026-12-13 at 20:00"), once its date-and-time stamps are converted.
const TEXT_DAY = /(?<![\d-])(\d{4})-(\d{2})-(\d{2})(?![\d-])/g

const validClock = (h: string, m: string, s?: string) =>
  Number(h) < 24 && Number(m) < 60 && (s === undefined || Number(s) < 60)

/** A UTC clock with no date, in IST: the clock alone, so it may wrap past midnight. */
function bareClock(h: string, m: string, s?: string): string | null {
  if (!validClock(h, m, s)) return null
  const w = wallClock(Date.UTC(2000, 0, 1, Number(h), Number(m), Number(s ?? 0)))
  return clock(w, s !== undefined)
}

const DAY_MS = 86_400_000

/** The last date the text gives before `offset`, as UTC midnight, or null. */
function textDayBefore(text: string, offset: number): { ms: number; key: string } | null {
  let found: { ms: number; key: string } | null = null
  for (const m of text.slice(0, offset).matchAll(TEXT_DAY)) {
    const [key, y, mo, d] = m
    const ms = Date.UTC(Number(y), Number(mo) - 1, Number(d))
    const check = new Date(ms)
    if (check.getUTCFullYear() === Number(y) && check.getUTCMonth() === Number(mo) - 1 && check.getUTCDate() === Number(d)) {
      found = { ms, key }
    }
  }
  return found
}

/**
 * A UTC clock with no zone and no date, in IST. Its day is the one the text gives before it, else the UTC day
 * that puts it nearest `anchorMs` (the incident's first signal). The IST date is printed only when it is not
 * the day it was read against (the text's date, or the incident's IST day), so a clock never reads as
 * another day's.
 */
function clockInIst(h: string, m: string, s: string | undefined, day: { ms: number; key: string } | null, anchorMs: number | null): string {
  const sinceMidnight = ((Number(h) * 60 + Number(m)) * 60 + Number(s ?? 0)) * 1000
  let ms: number
  let refDay: string | null = null
  if (day) {
    ms = day.ms + sinceMidnight
    refDay = day.key
  } else if (anchorMs !== null) {
    const midnight = Math.floor(anchorMs / DAY_MS) * DAY_MS
    ms = [midnight - DAY_MS, midnight, midnight + DAY_MS]
      .map((d) => d + sinceMidnight)
      .reduce((best, t) => (Math.abs(t - anchorMs) < Math.abs(best - anchorMs) ? t : best))
    refDay = istDayKey(new Date(anchorMs).toISOString())
  } else {
    ms = Date.UTC(2000, 0, 1) + sinceMidnight
  }
  const w = wallClock(ms)
  const shown = clock(w, s !== undefined)
  return refDay !== null && istDayKey(new Date(ms).toISOString()) !== refDay ? `${date(w)}, ${shown}` : shown
}

/**
 * The model's text with each UTC time in it shown in IST, keeping the precision it was written with:
 * "at 12:21:51Z" reads "at 17:51:51 IST", "2026-12-22T18:30Z" reads "23 Dec 2026, 00:00 IST". A time with no
 * zone is UTC too, as the evidence the model read is all UTC: "starting at 14:41" reads "starting at 20:11
 * IST", on the day the text gives, else the day of `anchor` (the incident's first signal, ISO). Only for
 * display: the stored text is never changed. Durations, ratios, ports, versions, IDs, one-digit hours and
 * times that name another zone or an offset are left as written.
 */
export function istTimesInText(text: string, anchor?: string | null): string {
  if (!text) return text
  const anchorParsed = anchor ? parse(anchor) : NaN
  const anchorMs = Number.isNaN(anchorParsed) ? null : anchorParsed
  return text
    .replace(
      STAMP,
      (whole, day: string, h: string, m: string, s: string | undefined, mark: string | undefined, offset: string | undefined, other: string | undefined) => {
        if (other !== undefined || !validClock(h, m, s)) return whole
        // With no zone at all, only a two-digit hour is read as a time.
        if (mark === undefined && offset === undefined && h.length !== 2) return whole
        const iso = `${day}T${h.padStart(2, '0')}:${m}:${s ?? '00'}${offset ?? 'Z'}`
        const ms = Date.parse(iso)
        if (Number.isNaN(ms)) return whole
        const w = wallClock(ms)
        return `${date(w)}, ${clock(w, s !== undefined)} ${ZONE_LABEL}`
      },
    )
    .replace(RANGE, (whole, h1: string, m1: string, s1: string | undefined, sep: string, h2: string, m2: string, s2: string | undefined) => {
      const from = bareClock(h1, m1, s1)
      const to = bareClock(h2, m2, s2)
      return from && to ? `${from}${sep}${to} ${ZONE_LABEL}` : whole
    })
    .replace(BARE, (whole, h: string, m: string, s: string | undefined) => {
      const shown = bareClock(h, m, s)
      return shown ? `${shown} ${ZONE_LABEL}` : whole
    })
    .replace(
      RANGE_NO_ZONE,
      (whole, h1: string, m1: string, s1: string | undefined, sep: string, h2: string, m2: string, s2: string | undefined, offset: number, all: string) => {
        if (!validClock(h1, m1, s1) || !validClock(h2, m2, s2)) return whole
        const day = textDayBefore(all, offset)
        return `${clockInIst(h1, m1, s1, day, anchorMs)}${sep}${clockInIst(h2, m2, s2, day, anchorMs)} ${ZONE_LABEL}`
      },
    )
    .replace(BARE_NO_ZONE, (whole, h: string, m: string, s: string | undefined, offset: number, all: string) => {
      if (!validClock(h, m, s)) return whole
      return `${clockInIst(h, m, s, textDayBefore(all, offset), anchorMs)} ${ZONE_LABEL}`
    })
}
