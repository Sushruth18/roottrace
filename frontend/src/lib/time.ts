/**
 * Every time the site shows is in IST (Asia/Kolkata), whatever the computer's own zone is (DESIGN.md, Times).
 * The API stores and sends UTC; only what is shown changes. Raw payloads, queries and hashes are shown as
 * stored, under a label that says they are UTC.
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
// 2026-12-13T12:21:51Z, 2026-12-13 12:21:51 UTC, 2026-12-13T20:21:51+08:00
const STAMP = new RegExp(
  String.raw`(?<![\d-])(\d{4}-\d{2}-\d{2})[T ]${CLOCK}(?:${UTC_MARK}|([+-]\d{2}:?\d{2})(?![\d:]))`,
  'g',
)
// 12:21–12:25Z, 12:21:51 to 12:22:23 UTC
const RANGE = new RegExp(String.raw`(?<![\d:.])${CLOCK}(\s*(?:–|—|-|to)\s*)${CLOCK}${UTC_MARK}`, 'g')
// 12:21:51Z, 12:22 UTC
const BARE = new RegExp(String.raw`(?<![\d:.])${CLOCK}${UTC_MARK}`, 'g')

const validClock = (h: string, m: string, s?: string) =>
  Number(h) < 24 && Number(m) < 60 && (s === undefined || Number(s) < 60)

/** A UTC clock with no date, in IST: the clock alone, so it may wrap past midnight. */
function bareClock(h: string, m: string, s?: string): string | null {
  if (!validClock(h, m, s)) return null
  const w = wallClock(Date.UTC(2000, 0, 1, Number(h), Number(m), Number(s ?? 0)))
  return clock(w, s !== undefined)
}

/**
 * The model's text with each UTC time in it shown in IST, keeping the precision it was written with:
 * "at 12:21:51Z" reads "at 17:51:51 IST", "2026-12-22T18:30Z" reads "23 Dec 2026, 00:00 IST". Only for
 * display: the stored text is never changed. Anything that is not clearly a UTC time is left as written.
 */
export function istTimesInText(text: string): string {
  if (!text) return text
  return text
    .replace(STAMP, (whole, day: string, h: string, m: string, s: string | undefined, offset: string | undefined) => {
      if (!validClock(h, m, s)) return whole
      const iso = `${day}T${h.padStart(2, '0')}:${m}:${s ?? '00'}${offset ?? 'Z'}`
      const ms = Date.parse(iso)
      if (Number.isNaN(ms)) return whole
      const w = wallClock(ms)
      return `${date(w)}, ${clock(w, s !== undefined)} ${ZONE_LABEL}`
    })
    .replace(RANGE, (whole, h1: string, m1: string, s1: string | undefined, sep: string, h2: string, m2: string, s2: string | undefined) => {
      const from = bareClock(h1, m1, s1)
      const to = bareClock(h2, m2, s2)
      return from && to ? `${from}${sep}${to} ${ZONE_LABEL}` : whole
    })
    .replace(BARE, (whole, h: string, m: string, s: string | undefined) => {
      const shown = bareClock(h, m, s)
      return shown ? `${shown} ${ZONE_LABEL}` : whole
    })
}
