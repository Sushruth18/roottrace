// Every time inside the S7 mock's AI-written text reads in IST once shown (DESIGN.md, Times). The page converts
// only times marked as UTC ("10:07:12Z"), so a bare clock in the mock would be shown as UTC with no zone.
import { describe, expect, it } from 'vitest'

import { istTimesInText } from '@/lib/time'
import { s7Investigation, s7ProposedAction } from '@/mocks/s7'

/** Every string in a value, walked through objects and arrays. */
function strings(value: unknown, out: string[] = []): string[] {
  if (typeof value === 'string') out.push(value)
  else if (Array.isArray(value)) value.forEach((v) => strings(v, out))
  else if (value && typeof value === 'object') Object.values(value).forEach((v) => strings(v, out))
  return out
}

// A clock (10:07 or 10:07:12) that the display left without " IST" after it.
const UNZONED_CLOCK = /(?<![\d:.])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])(?! IST)/

describe("the S7 mock's AI-written text", () => {
  it.each([
    ['investigation', s7Investigation],
    ['proposed action', s7ProposedAction],
  ])('shows every time in the %s in IST', (_, record) => {
    const unzoned = strings(record)
      .map((text) => istTimesInText(text))
      .filter((text) => UNZONED_CLOCK.test(text))
    expect(unzoned).toEqual([])
  })
})
