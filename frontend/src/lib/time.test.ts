import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  formatIstClock,
  formatIstDate,
  formatIstDateTime,
  formatIstTime,
  formatIstWindow,
  istDayKey,
  istInputToUtc,
  istTimesInText,
} from '@/lib/time'

// The computer's own zone must never matter. Node reads TZ again whenever it changes.
const ZONES = ['UTC', 'America/Los_Angeles', 'Asia/Kolkata', 'Pacific/Kiritimati', 'Pacific/Pago_Pago']
const onComputerIn = (zone: string) => vi.stubEnv('TZ', zone)
afterEach(() => {
  vi.unstubAllEnvs()
})

describe('the shared formatter, in IST whatever the computer’s zone', () => {
  it.each(ZONES)('reads the same on a computer set to %s', (zone) => {
    onComputerIn(zone)
    expect(formatIstDateTime('2026-12-23T15:30:38Z')).toBe('23 Dec 2026, 21:00:38 IST')
    expect(formatIstTime('2026-12-23T15:30:38Z')).toBe('21:00:38 IST')
    expect(formatIstClock('2026-12-23T15:30:38Z')).toBe('21:00:38')
    expect(formatIstDate('2026-12-23T15:30:38Z')).toBe('23 Dec 2026')
    expect(istDayKey('2026-12-23T15:30:38Z')).toBe('2026-12-23')
  })

  it('changes the date at midnight IST, not at midnight UTC', () => {
    expect(formatIstDateTime('2026-12-22T18:29:59Z')).toBe('22 Dec 2026, 23:59:59 IST')
    expect(formatIstDateTime('2026-12-22T18:30:00Z')).toBe('23 Dec 2026, 00:00:00 IST')
    expect(istDayKey('2026-12-22T18:29:59Z')).toBe('2026-12-22')
    expect(istDayKey('2026-12-22T18:30:00Z')).toBe('2026-12-23')
    // Still 22 December in UTC, already 23 December in IST, and the other way round.
    expect(formatIstDate('2026-12-22T23:59:59Z')).toBe('23 Dec 2026')
    expect(formatIstDate('2026-12-23T00:00:00Z')).toBe('23 Dec 2026')
  })

  it('changes the year at midnight IST on 31 December', () => {
    expect(formatIstDateTime('2026-12-31T18:30:00Z')).toBe('1 Jan 2027, 00:00:00 IST')
    expect(formatIstDateTime('2026-12-31T18:29:59Z')).toBe('31 Dec 2026, 23:59:59 IST')
  })

  it('writes every month the same short way, with no leading zero on the day', () => {
    expect(formatIstDate('2026-09-05T00:00:00Z')).toBe('5 Sep 2026')
    expect(formatIstDate('2026-06-15T00:00:00Z')).toBe('15 Jun 2026')
  })

  it('uses 00 to 23 for the hour', () => {
    expect(formatIstClock('2026-12-23T18:30:00Z')).toBe('00:00:00')
    expect(formatIstClock('2026-12-23T18:29:00Z')).toBe('23:59:00')
  })

  it('reads an offset the API wrote, and a time with no offset as UTC, as the backend does', () => {
    expect(formatIstDateTime('2026-12-24T02:30:38+05:30')).toBe('24 Dec 2026, 02:30:38 IST')
    expect(formatIstDateTime('2026-12-23T23:30:38+02:00')).toBe('24 Dec 2026, 03:00:38 IST')
    for (const zone of ZONES) {
      onComputerIn(zone)
      expect(formatIstDateTime('2026-12-23T15:30:38')).toBe('23 Dec 2026, 21:00:38 IST')
      expect(formatIstDateTime('2026-12-23T15:30:38.123456')).toBe('23 Dec 2026, 21:00:38 IST')
    }
  })

  it('drops fractions of a second without rounding up', () => {
    expect(formatIstTime('2026-12-13T12:21:51.994957Z')).toBe('17:51:51 IST')
  })

  it('shows the empty mark for no time and the text as given for one it cannot read', () => {
    expect(formatIstDateTime(null)).toBe('—')
    expect(formatIstDateTime(undefined, 'at an unknown time')).toBe('at an unknown time')
    expect(formatIstDateTime('soon')).toBe('soon')
    expect(formatIstTime('')).toBe('—')
  })
})

describe('a window of clock times', () => {
  it('is two clocks, or one when they match or one is missing', () => {
    expect(formatIstWindow('2026-12-13T12:21:51Z', '2026-12-13T12:22:50Z')).toBe('17:51:51 – 17:52:50')
    expect(formatIstWindow('2026-12-13T12:21:51Z', '2026-12-13T12:21:51Z')).toBe('17:51:51')
    expect(formatIstWindow(null, '2026-12-13T12:21:51Z')).toBe('17:51:51')
    expect(formatIstWindow(null, null)).toBe('—')
  })
})

describe('the Since field: IST in, UTC to the API', () => {
  it.each(ZONES)('turns a date into midnight IST, on a computer set to %s', (zone) => {
    onComputerIn(zone)
    expect(istInputToUtc('2026-12-23')).toBe('2026-12-22T18:30:00Z')
    expect(istInputToUtc('2026-12-23T13:00')).toBe('2026-12-23T07:30:00Z')
  })

  it('takes a space or a T, with or without seconds', () => {
    expect(istInputToUtc('2026-12-23 00:00')).toBe('2026-12-22T18:30:00Z')
    expect(istInputToUtc(' 2026-12-23T05:29:59 ')).toBe('2026-12-22T23:59:59Z')
    expect(istInputToUtc('2026-01-01T03:00')).toBe('2025-12-31T21:30:00Z')
  })

  it('leaves a value that names its own zone, and one it cannot read, for the API to judge', () => {
    expect(istInputToUtc('2026-12-23T13:00Z')).toBe('2026-12-23T13:00Z')
    expect(istInputToUtc('2026-12-23T13:00+02:00')).toBe('2026-12-23T13:00+02:00')
    expect(istInputToUtc('abc')).toBe('abc')
    expect(istInputToUtc('2026-13-40')).toBe('2026-13-40')
    expect(istInputToUtc('2026-12-23T25:00')).toBe('2026-12-23T25:00')
    expect(istInputToUtc('')).toBe('')
  })
})

describe('UTC times inside AI-written text', () => {
  it('shows a bare UTC clock in IST, keeping its precision', () => {
    expect(istTimesInText('At 12:21:51Z, payment rollout deployed 1.5.0.')).toBe(
      'At 17:51:51 IST, payment rollout deployed 1.5.0.',
    )
    expect(istTimesInText('errors from 12:22 UTC on')).toBe('errors from 17:52 IST on')
    expect(istTimesInText('at 12:22:23.5Z [E-L-003]')).toBe('at 17:52:23 IST [E-L-003]')
  })

  it('shows a full timestamp with its IST date, which may be the next day', () => {
    expect(istTimesInText('rolled out at 2026-12-13T12:21:51Z.')).toBe('rolled out at 13 Dec 2026, 17:51:51 IST.')
    expect(istTimesInText('since 2026-12-22 18:30:00 UTC')).toBe('since 23 Dec 2026, 00:00:00 IST')
    expect(istTimesInText('at 2026-12-22T18:30Z')).toBe('at 23 Dec 2026, 00:00 IST')
    expect(istTimesInText('at 2026-12-22T20:30:00+02:00')).toBe('at 23 Dec 2026, 00:00:00 IST')
  })

  it('wraps a bare clock past midnight IST', () => {
    expect(istTimesInText('began at 18:30Z')).toBe('began at 00:00 IST')
    expect(istTimesInText('began at 20:15:00Z')).toBe('began at 01:45:00 IST')
  })

  it('shows both ends of a range that names UTC once', () => {
    expect(istTimesInText('between 12:21–12:25Z')).toBe('between 17:51–17:55 IST')
    expect(istTimesInText('from 12:21:51 to 12:22:23 UTC')).toBe('from 17:51:51 to 17:52:23 IST')
  })

  it('leaves everything else exactly as written', () => {
    const plain = 'p95 rose to 1.2 s at 12:21 in version 1.5.0; ratio 0.18 [E-M-001]. UTC is not a time. E-C-001'
    expect(istTimesInText(plain)).toBe(plain)
    expect(istTimesInText('25:00Z and 12:61Z')).toBe('25:00Z and 12:61Z')
    expect(istTimesInText('')).toBe('')
  })
})

describe('the test itself', () => {
  it('really moves the computer’s zone', () => {
    onComputerIn('Pacific/Kiritimati') // UTC+14
    expect(new Date('2026-12-23T15:30:38Z').getHours()).toBe(5)
    onComputerIn('America/Los_Angeles') // UTC-8
    expect(new Date('2026-12-23T15:30:38Z').getHours()).toBe(7)
  })
})
