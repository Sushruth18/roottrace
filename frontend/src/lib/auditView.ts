// What the Audit page needs beyond the API calls: filters kept in the URL, the backend's 422 wording split
// per field, links from an entry to where it happened, and a safe merge of loaded pages.
import type { ApiError } from '@/lib/apiError'
import type { AuditLogEntry } from '@/types/api'

/** One request asks for this many entries. Older ones come with "Load older entries". */
export const AUDIT_PAGE_SIZE = 50

export const AUDIT_FILTER_KEYS = ['actor', 'entity', 'q', 'since'] as const
export type AuditFilterKey = (typeof AUDIT_FILTER_KEYS)[number]
/** Only the filters that are set: trimmed, never empty (the API answers 422 to an empty `since`). */
export type AuditUrlFilters = Partial<Record<AuditFilterKey, string>>

const ENTRY_PARAM = 'entry'

export function readAuditFilters(params: URLSearchParams): AuditUrlFilters {
  const out: AuditUrlFilters = {}
  for (const key of AUDIT_FILTER_KEYS) {
    const value = params.get(key)?.trim()
    if (value) out[key] = value
  }
  return out
}

export function hasAuditFilters(filters: AuditUrlFilters): boolean {
  return AUDIT_FILTER_KEYS.some((key) => Boolean(filters[key]))
}

/** A copy of the params with one filter set, or removed when the value is blank. */
export function setAuditParam(params: URLSearchParams, key: AuditFilterKey, value: string): URLSearchParams {
  const next = new URLSearchParams(params)
  const trimmed = value.trim()
  if (trimmed) next.set(key, trimmed)
  else next.delete(key)
  return next
}

/** Removes the four filters. A pinned entry (?entry=) is not a filter and stays. */
export function clearAuditFilters(params: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(params)
  for (const key of AUDIT_FILTER_KEYS) next.delete(key)
  return next
}

export function readEntryParam(params: URLSearchParams): number | null {
  const raw = params.get(ENTRY_PARAM)
  if (!raw || !/^\d+$/.test(raw)) return null
  const id = Number(raw)
  return Number.isSafeInteger(id) && id > 0 ? id : null
}

export function withEntryParam(params: URLSearchParams, id: number | null): URLSearchParams {
  const next = new URLSearchParams(params)
  if (id === null) next.delete(ENTRY_PARAM)
  else next.set(ENTRY_PARAM, String(id))
  return next
}

/** Messages by the field they belong to. `page` holds limit, before_id and anything unrecognised. */
export type AuditFieldErrors = Partial<Record<AuditFilterKey | 'page', string>>

const FIELD_PREFIX = /(?:^|; )query\.(\w+): /g

/**
 * The backend joins every bad query field into one message: "query.since: <why>; query.limit: <why>".
 * Returns null unless the error is a 422.
 */
export function auditFieldErrors(err: unknown): AuditFieldErrors | null {
  const status = (err as { status?: unknown } | null)?.status
  if (status !== 422) return null
  const message = (err as ApiError).message
  const marks = [...message.matchAll(FIELD_PREFIX)]
  if (marks.length === 0) return { page: message }

  const out: AuditFieldErrors = {}
  const pageParts: string[] = []
  marks.forEach((mark, i) => {
    const field = mark[1]
    const start = (mark.index ?? 0) + mark[0].length
    const end = marks[i + 1]?.index ?? message.length
    const text = message.slice(start, end)
    if ((AUDIT_FILTER_KEYS as readonly string[]).includes(field)) out[field as AuditFilterKey] = text
    else pageParts.push(`${field}: ${text}`)
  })
  if (pageParts.length > 0) out.page = pageParts.join('; ')
  return out
}

export interface AuditLink {
  to: string
  label: string
}

const PLAIN_ID = /^[A-Za-z0-9][A-Za-z0-9_-]*$/

/**
 * Where an entry happened, only when the row itself says so. An incident entry is the incident. Any other
 * entry has an incident only if its payload names one. The backend's action and hypothesis rows do not,
 * and their ids are not incident ids, so those get no link.
 */
export function auditEntryLink(entry: AuditLogEntry): AuditLink | null {
  if (entry.entity === 'incident' && PLAIN_ID.test(entry.entity_id)) {
    return { to: `/incidents/${encodeURIComponent(entry.entity_id)}`, label: `Incident ${entry.entity_id}` }
  }
  const incidentId = entry.payload.incident_id
  if (typeof incidentId !== 'string' || !PLAIN_ID.test(incidentId)) return null
  const id = encodeURIComponent(incidentId)
  if (entry.entity === 'action') return { to: `/incidents/${id}?tab=actions`, label: `Actions of ${incidentId}` }
  return { to: `/incidents/${id}`, label: `Incident ${incidentId}` }
}

/** Entries from several pages as one list: each id once, newest first. */
export function uniqueNewestFirst(entries: readonly AuditLogEntry[]): AuditLogEntry[] {
  const byId = new Map<number, AuditLogEntry>()
  for (const entry of entries) if (!byId.has(entry.id)) byId.set(entry.id, entry)
  return [...byId.values()].sort((a, b) => b.id - a.id)
}
