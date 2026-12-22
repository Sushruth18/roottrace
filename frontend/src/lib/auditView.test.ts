// Pure helpers behind the Audit page: filters in the URL, 422 messages, links, de-duplication.
import { describe, expect, it } from 'vitest'

import { ApiError } from '@/lib/apiError'
import {
  auditEntryLink,
  auditFieldErrors,
  clearAuditFilters,
  hasAuditFilters,
  readAuditFilters,
  readEntryParam,
  setAuditParam,
  uniqueNewestFirst,
} from '@/lib/auditView'
import type { AuditLogEntry } from '@/types/api'

function entry(over: Partial<AuditLogEntry> & { id: number }): AuditLogEntry {
  return {
    at: '2026-12-13T13:51:15.841262Z',
    actor: 'user',
    event: 'hypothesis.reviewed',
    entity: 'hypothesis',
    entity_id: '8b6b0f60-aa38-4b5e-84b9-d2dd2778205b',
    payload: {},
    prev_hash: null,
    hash: `h${over.id}`,
    actor_user_id: null,
    ...over,
  }
}

describe('filters in the URL', () => {
  it('reads the four filters and ignores blanks and unknown params', () => {
    const params = new URLSearchParams('actor=executor&entity=&q=%20timeout%20&since=2026-12-13&x=1&entry=4')
    expect(readAuditFilters(params)).toEqual({ actor: 'executor', q: 'timeout', since: '2026-12-13' })
  })

  it('writes one filter, removes it when blank, and keeps the others', () => {
    const base = new URLSearchParams('actor=user&entry=4')
    expect(setAuditParam(base, 'q', 'abc').toString()).toBe('actor=user&entry=4&q=abc')
    expect(setAuditParam(base, 'actor', '  ').toString()).toBe('entry=4')
  })

  it('clears the filters but keeps the pinned entry', () => {
    const base = new URLSearchParams('actor=user&q=a&entity=x&since=2026-01-01&entry=4')
    expect(clearAuditFilters(base).toString()).toBe('entry=4')
    expect(hasAuditFilters(readAuditFilters(base))).toBe(true)
    expect(hasAuditFilters(readAuditFilters(clearAuditFilters(base)))).toBe(false)
  })

  it('reads the pinned entry only as a positive whole number', () => {
    expect(readEntryParam(new URLSearchParams('entry=12'))).toBe(12)
    for (const bad of ['entry=0', 'entry=-3', 'entry=1.5', 'entry=abc', 'entry=', '']) {
      expect(readEntryParam(new URLSearchParams(bad))).toBeNull()
    }
  })
})

describe('422 messages', () => {
  it('splits the backend message per field, as the real API words it', () => {
    const err = new ApiError(
      422,
      'query.since: Input should be a valid datetime or date, input is too short; query.limit: Input should be greater than or equal to 1; query.before_id: Input should be greater than or equal to 1',
      'validation_error',
    )
    expect(auditFieldErrors(err)).toEqual({
      since: 'Input should be a valid datetime or date, input is too short',
      page: 'limit: Input should be greater than or equal to 1; before_id: Input should be greater than or equal to 1',
    })
  })

  it('keeps an unparsed 422 message as a page-level message', () => {
    expect(auditFieldErrors(new ApiError(422, 'Something odd', 'validation_error'))).toEqual({ page: 'Something odd' })
  })

  it('is null for anything that is not a 422', () => {
    expect(auditFieldErrors(new ApiError(500, 'boom'))).toBeNull()
    expect(auditFieldErrors(new Error('network'))).toBeNull()
  })
})

describe('links', () => {
  it('links an incident entry to the incident', () => {
    expect(auditEntryLink(entry({ id: 1, entity: 'incident', entity_id: 'INC-0001' }))).toEqual({
      to: '/incidents/INC-0001',
      label: 'Incident INC-0001',
    })
  })

  it('links an action to its incident only when the payload says which incident', () => {
    const withIncident = entry({ id: 2, entity: 'action', payload: { incident_id: 'INC-0007' } })
    expect(auditEntryLink(withIncident)).toEqual({
      to: '/incidents/INC-0007?tab=actions',
      label: 'Actions of INC-0007',
    })
    // The real backend's action rows carry no incident_id: nothing correct to link to.
    expect(auditEntryLink(entry({ id: 3, entity: 'action', payload: { action_id: 'rollback_deployment' } }))).toBeNull()
  })

  it('refuses an incident_id that is not a plain id', () => {
    for (const bad of ['', '../x', 'INC 1', 7, null]) {
      expect(auditEntryLink(entry({ id: 4, entity: 'alert', payload: { incident_id: bad } }))).toBeNull()
    }
  })
})

describe('uniqueNewestFirst', () => {
  it('drops repeated ids and orders by id, newest first', () => {
    const out = uniqueNewestFirst([entry({ id: 5 }), entry({ id: 4 }), entry({ id: 6 }), entry({ id: 5 })])
    expect(out.map((e) => e.id)).toEqual([6, 5, 4])
  })
})
