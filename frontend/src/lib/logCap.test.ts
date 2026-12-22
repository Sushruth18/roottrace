// The investigation says when error log lines were capped (backend/app/ai/pack_collect.py, gaps_of); only then
// is a count of 500 a lower bound.
import { describe, expect, it } from 'vitest'

import { formatLogCount, parseLogCap } from '@/lib/logCap'

const NOTE = 'error log lines capped at 500 for gateway, order, payment: counts are lower bounds'

describe('parseLogCap', () => {
  it('reads the limit and the services from the data gap', () => {
    const cap = parseLogCap(['no cpu or memory metrics', NOTE])
    expect(cap?.limit).toBe(500)
    expect([...(cap?.services ?? [])].sort()).toEqual(['gateway', 'order', 'payment'])
  })

  it('is null when no gap says so, or there are no gaps at all', () => {
    expect(parseLogCap(['no cpu or memory metrics'])).toBeNull()
    expect(parseLogCap([])).toBeNull()
    expect(parseLogCap(undefined)).toBeNull()
  })

  it('does not take a loosely similar sentence for the note', () => {
    expect(parseLogCap(['the logs were capped somewhere'])).toBeNull()
  })
})

describe('formatLogCount', () => {
  const cap = parseLogCap([NOTE.replace('gateway, order, payment', 'payment')])

  it('shows 500+ for a count at the limit on a capped service', () => {
    expect(formatLogCount(500, 'payment', cap)).toBe('500+')
  })

  it('leaves a count below the limit, a service the note does not name, and a missing note alone', () => {
    expect(formatLogCount(120, 'payment', cap)).toBe('120')
    expect(formatLogCount(500, 'gateway', cap)).toBe('500')
    expect(formatLogCount(500, 'payment', null)).toBe('500')
  })

  it('has nothing to show for a missing count', () => {
    expect(formatLogCount(undefined, 'payment', cap)).toBeUndefined()
  })
})
