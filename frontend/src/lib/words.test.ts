import { describe, expect, it } from 'vitest'

import { formatDuration, listNames } from '@/lib/words'

describe('listNames', () => {
  it('joins with commas and a final "and"', () => {
    expect(listNames([])).toBe('')
    expect(listNames(['payment'])).toBe('payment')
    expect(listNames(['payment', 'order'])).toBe('payment and order')
    expect(listNames(['payment', 'order', 'gateway'])).toBe('payment, order and gateway')
  })
})

describe('formatDuration', () => {
  it('reads like a person would say it', () => {
    expect(formatDuration(48_000)).toBe('48 s')
    expect(formatDuration(468_000)).toBe('7 min 48 s')
    expect(formatDuration(420_000)).toBe('7 min')
    expect(formatDuration(3_780_000)).toBe('1 h 3 min')
    expect(formatDuration(-1)).toBeNull()
    expect(formatDuration(NaN)).toBeNull()
  })
})
