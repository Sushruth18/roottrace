// The mock audit endpoints behave like backend/app/api/audit.py: newest first, exact matches,
// before_id paging, and the same 422 wording. A broken-chain scenario exists for the page.
import { afterEach, describe, expect, it, vi } from 'vitest'

async function freshStore(search = '') {
  vi.resetModules()
  window.history.replaceState({}, '', `/audit${search}`)
  return import('@/mocks/store')
}

afterEach(() => window.history.replaceState({}, '', '/'))

describe('mock GET /audit', () => {
  it('returns newest first, with entity and actor as exact matches', async () => {
    const { mockListAuditLog } = await freshStore()
    const all = await mockListAuditLog()
    expect(all.map((e) => e.id)).toEqual([...all.map((e) => e.id)].sort((a, b) => b - a))
    expect(await mockListAuditLog({ entity: 'invest' })).toEqual([]) // not a substring match
    const inv = await mockListAuditLog({ entity: 'investigation' })
    expect(inv.length).toBeGreaterThan(0)
    expect(inv.every((e) => e.entity === 'investigation')).toBe(true)
  })

  it('pages with limit and before_id', async () => {
    const { mockListAuditLog } = await freshStore()
    const first = await mockListAuditLog({ limit: 2 })
    const second = await mockListAuditLog({ limit: 2, before_id: first[1].id })
    expect(second[0].id).toBe(first[1].id - 1)
    expect((await mockListAuditLog({ before_id: 5, limit: 1 })).map((e) => e.id)).toEqual([4])
  })

  it('answers 422 in the real wording, one message for all bad fields', async () => {
    const { mockListAuditLog } = await freshStore()
    const err = await mockListAuditLog({ since: 'nonsense', limit: 0, before_id: 0 }).catch((e) => e)
    expect(err.name).toBe('ApiError') // not instanceof: resetModules loads a second copy of the class
    expect(err.status).toBe(422)
    expect(err.code).toBe('validation_error')
    expect(err.message).toBe(
      'query.since: Input should be a valid datetime or date, input is too short; query.limit: Input should be greater than or equal to 1; query.before_id: Input should be greater than or equal to 1',
    )
    const tooBig = await mockListAuditLog({ limit: 501 }).catch((e) => e)
    expect(tooBig.message).toBe('query.limit: Input should be less than or equal to 500')
    const month = await mockListAuditLog({ since: '2026-13-45' }).catch((e) => e)
    expect(month.message).toBe('query.since: Input should be a valid datetime or date, month value is outside expected range of 1-12')
  })

  it('reads a date, or a datetime without offset, as UTC', async () => {
    const { mockListAuditLog } = await freshStore()
    const day = await mockListAuditLog({ since: '2026-11-30' })
    expect(day.length).toBeGreaterThan(0)
    const later = await mockListAuditLog({ since: '2026-11-30T10:11:14' })
    expect(later.every((e) => Date.parse(e.at) >= Date.parse('2026-11-30T10:11:14Z'))).toBe(true)
    expect(later.length).toBeLessThan(day.length)
  })
})

describe('mock GET /audit/verify', () => {
  it('is intact by default and counts every entry', async () => {
    const { mockListAuditLog, mockVerifyAuditChain } = await freshStore()
    const all = await mockListAuditLog()
    expect(await mockVerifyAuditChain()).toEqual({ valid: true, checked_entries: all.length, broken_at_id: null })
  })

  it('?mock=audit-broken breaks at entry 4 and counts entries up to and including it', async () => {
    const { mockVerifyAuditChain } = await freshStore('?mock=audit-broken')
    expect(await mockVerifyAuditChain()).toEqual({ valid: false, checked_entries: 4, broken_at_id: 4 })
  })

  it('?mock=audit-long has more than two pages and stays intact', async () => {
    const { mockListAuditLog, mockVerifyAuditChain } = await freshStore('?mock=audit-long')
    expect((await mockListAuditLog({ limit: 500 })).length).toBeGreaterThan(120)
    expect((await mockVerifyAuditChain()).valid).toBe(true)
  })
})
