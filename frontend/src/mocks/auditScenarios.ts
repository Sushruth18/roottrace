/**
 * Mock audit log helpers: the backend's query rules (backend/app/api/audit.py) and two scenarios.
 * Pick one with `?mock=` in the page URL:
 *   audit-broken  entry 4 was changed after it was written, so the chain breaks there
 *   audit-long    more than two pages of entries, to try "Load older entries"
 */
import { ApiError } from '@/lib/apiError'
import { computeMockAuditHash, GENESIS_AUDIT_HASH } from '@/mocks/s7'
import type { AuditActor, AuditLogEntry, AuditLogFilters } from '@/types/api'

export const AUDIT_DEFAULT_LIMIT = 100
export const AUDIT_MAX_LIMIT = 500

export function auditScenario(): string | null {
  if (typeof window === 'undefined') return null
  return new URLSearchParams(window.location.search).get('mock')
}

const LONG_EVENTS: { actor: AuditActor; event: string; entity: string; payload: Record<string, unknown> }[] = [
  { actor: 'system', event: 'alert.received', entity: 'alert', payload: { name: 'HighErrorRate', service: 'order' } },
  { actor: 'gemini', event: 'llm.called', entity: 'investigation', payload: { model: 'gemini-2.5-flash', status: 'ok' } },
  { actor: 'user', event: 'hypothesis.reviewed', entity: 'hypothesis', payload: { verdict: 'confirm', note_len: 0 } },
  { actor: 'executor', event: 'action.dry_run', entity: 'action', payload: { operation: 'dry_run', outcome: 'ok' } },
  { actor: 'system', event: 'incident.created', entity: 'incident', payload: { services: ['order', 'payment'] } },
]

function chain(rows: Omit<AuditLogEntry, 'id' | 'prev_hash' | 'hash'>[], from: AuditLogEntry[]): AuditLogEntry[] {
  const out = [...from]
  for (const row of rows) {
    const last = out[out.length - 1]
    const prevHash = last ? last.hash : GENESIS_AUDIT_HASH
    out.push({ id: (last?.id ?? 0) + 1, ...row, prev_hash: prevHash, hash: computeMockAuditHash(prevHash, row) })
  }
  return out
}

/** The seed log, changed for the scenario in the URL. Every entry stays chained unless the scenario breaks it. */
export function applyAuditScenario(seed: AuditLogEntry[], scenario: string | null): AuditLogEntry[] {
  if (scenario === 'audit-long') {
    const start = Date.parse('2026-12-01T08:00:00Z')
    const extra = Array.from({ length: 130 }, (_, i) => {
      const kind = LONG_EVENTS[i % LONG_EVENTS.length]
      const n = String(i + 1).padStart(4, '0')
      return {
        at: new Date(start + i * 97_000).toISOString(),
        actor: kind.actor,
        event: kind.event,
        entity: kind.entity,
        entity_id:
          kind.entity === 'incident' ? `INC-${n}` : `${n.padStart(8, '0')}-aa38-4b5e-84b9-d2dd2778205b`,
        payload: { ...kind.payload, seq: i + 1 },
        actor_user_id: kind.actor === 'user' ? 'd3c3b75b-291e-4292-aee9-8f2b41d77793' : null,
      }
    })
    return chain(extra, seed.map((e) => ({ ...e, payload: { ...e.payload } })))
  }
  const rows = seed.map((e) => ({ ...e, payload: { ...e.payload } }))
  if (scenario === 'audit-broken') {
    // Written once, changed later: the stored hash no longer matches the content.
    const victim = rows.find((e) => e.id === 4)
    if (victim) victim.payload = { ...victim.payload, status: 'edited after the fact' }
  }
  return rows
}

type SinceCheck = { ok: true; ms: number } | { ok: false; why: string }

// pydantic's phrasing for the common ways a datetime fails; any other failure falls under "extra characters".
function checkSince(value: string): SinceCheck {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/.exec(value)
  if (!m) return { ok: false, why: value.length < 10 ? 'input is too short' : 'unexpected extra characters at the end of the input' }
  const [, , month, day, hour, minute, second, offset] = m
  if (Number(month) < 1 || Number(month) > 12) return { ok: false, why: 'month value is outside expected range of 1-12' }
  if (Number(day) < 1 || Number(day) > 31) return { ok: false, why: 'day value is outside expected range of 1-31' }
  if (hour !== undefined && Number(hour) > 23) return { ok: false, why: 'hour value is outside expected range of 0-23' }
  if (minute !== undefined && Number(minute) > 59) return { ok: false, why: 'minute value is outside expected range of 0-59' }
  if (second !== undefined && Number(second) > 59) return { ok: false, why: 'second value is outside expected range of 0-59' }
  // No offset means UTC, as in the backend.
  const iso = value.replace(' ', 'T')
  const ms = Date.parse(hour !== undefined && !offset ? `${iso}Z` : iso)
  return Number.isNaN(ms) ? { ok: false, why: 'unexpected extra characters at the end of the input' } : { ok: true, ms }
}

/** Throws the backend's 422 (one message, every bad field joined with "; ") or returns the parsed query. */
export function validateAuditQuery(filters: AuditLogFilters = {}): { sinceMs: number | null; limit: number } {
  const problems: string[] = []
  let sinceMs: number | null = null
  if (filters.since !== undefined) {
    const result = checkSince(filters.since)
    if (result.ok) sinceMs = result.ms
    else problems.push(`query.since: Input should be a valid datetime or date, ${result.why}`)
  }
  const limit = filters.limit ?? AUDIT_DEFAULT_LIMIT
  if (!Number.isInteger(limit)) problems.push('query.limit: Input should be a valid integer, unable to parse string as an integer')
  else if (limit < 1) problems.push('query.limit: Input should be greater than or equal to 1')
  else if (limit > AUDIT_MAX_LIMIT) problems.push(`query.limit: Input should be less than or equal to ${AUDIT_MAX_LIMIT}`)
  const before = filters.before_id
  if (before !== undefined && !Number.isInteger(before)) {
    problems.push('query.before_id: Input should be a valid integer, unable to parse string as an integer')
  } else if (before !== undefined && before < 1) {
    problems.push('query.before_id: Input should be greater than or equal to 1')
  }
  if (problems.length > 0) throw new ApiError(422, problems.join('; '), 'validation_error')
  return { sinceMs, limit }
}
