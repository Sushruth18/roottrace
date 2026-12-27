// What the Audit page needs beyond the API calls: filters kept in the URL, the backend's 422 wording split
// per field, links from an entry to where it happened, and a safe merge of loaded pages.
import type { ApiError } from '@/lib/apiError'
import { formatIstDate } from '@/lib/time'
import type { AuditActor, AuditLogEntry, AuditVerifyResult } from '@/types/api'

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

/** What the check of the whole log has established so far. Only a reply that says valid is `intact`. */
export type ChainState =
  | { kind: 'checking' }
  | { kind: 'failed'; error: unknown }
  | { kind: 'broken'; at: number | null; checked: number }
  | { kind: 'intact'; checked: number }

export function chainState(check: {
  isFetching: boolean
  isError: boolean
  error: unknown
  data: AuditVerifyResult | undefined
}): ChainState {
  if (check.isFetching || (!check.isError && !check.data)) return { kind: 'checking' }
  if (check.isError || !check.data) return { kind: 'failed', error: check.error }
  const { valid, broken_at_id, checked_entries } = check.data
  return valid ? { kind: 'intact', checked: checked_entries } : { kind: 'broken', at: broken_at_id ?? null, checked: checked_entries }
}

/**
 * How the line is drawn at an entry. The check walks from the oldest entry and stops at the first that does not
 * match, so older ones passed and newer ones were never looked at.
 */
export type LineState = 'checked' | 'unchecked' | 'broken'

export function lineState(chain: ChainState, id: number): LineState {
  if (chain.kind === 'intact') return 'checked'
  if (chain.kind !== 'broken' || chain.at === null || id > chain.at) return 'unchecked'
  return id === chain.at ? 'broken' : 'checked'
}

/** The backend's events in plain words. An event that is not here is shown by its raw name. */
const EVENT_TITLES: Record<string, string> = {
  'alert.received': 'Alert received',
  'incident.created': 'Incident opened',
  'investigation.started': 'Investigation started',
  'llm.called': 'AI model called',
  'hypothesis.proposed': 'Cause proposed',
  'hypothesis.updated': 'Cause updated',
  'hypothesis.reviewed': 'Cause reviewed',
  'action.proposed': 'Fix proposed',
  'action.dry_run_requested': 'Dry-run requested',
  'action.dry_run': 'Dry-run',
  'action.approved': 'Fix approved',
  'action.approval_rejected': 'Approval rejected',
  'action.execute_requested': 'Execution requested',
  'action.execution_interrupted': 'Execution interrupted',
  'action.reconciled': 'Execution reconciled',
  'action.blocked': 'Fix blocked',
  'action.cancelled': 'Fix cancelled',
  'action.executed': 'Fix run', // whatever came of it: the payload has the outcome
  'action.observed': 'Cluster read',
  'action.verification_started': 'Check of the fix started',
  'action.verified': 'Check of the fix passed',
  'action.verification_failed': 'Check of the fix not passed',
}
export const eventTitle = (event: string): string | null => (Object.hasOwn(EVENT_TITLES, event) ? EVENT_TITLES[event] : null)

const ACTOR_NAMES: Record<AuditActor, string> = { user: 'A person', system: 'System', gemini: 'Gemini', executor: 'Executor' }
export const actorName = (actor: string): string => (ACTOR_NAMES as Record<string, string | undefined>)[actor] ?? actor

export interface AuditDay {
  /** "13 Dec 2026", in India. */
  day: string
  entries: AuditLogEntry[]
}

/** The entries by their day in India, in the order given. */
export function groupByIstDay(entries: readonly AuditLogEntry[]): AuditDay[] {
  const days: AuditDay[] = []
  for (const entry of entries) {
    const day = formatIstDate(entry.at)
    const last = days.at(-1)
    if (last?.day === day) last.entries.push(entry)
    else days.push({ day, entries: [entry] })
  }
  return days
}

const CONFIG_MAP_TITLES: Record<string, string> = {
  'action.dry_run_requested': 'ConfigMap dry-run requested',
  'action.dry_run': 'ConfigMap dry-run',
  'action.approved': 'ConfigMap revert approved',
  'action.approval_rejected': 'ConfigMap approval rejected',
  'action.execute_requested': 'ConfigMap revert requested',
  'action.execution_interrupted': 'ConfigMap revert interrupted',
  'action.executed': 'ConfigMap revert attempt',
  'action.observed': 'ConfigMap and Deployment checked',
  'action.reconciled': 'ConfigMap revert reconciled',
  'action.blocked': 'ConfigMap request blocked',
  'action.cancelled': 'ConfigMap revert cancelled',
  'action.verification_started': 'ConfigMap recovery check started',
  'action.verified': 'ConfigMap recovery verified',
  'action.verification_failed': 'ConfigMap recovery unconfirmed',
}

/** The API and executor identify the catalog entry under different keys. */
export function isConfigMapEntry(entry: AuditLogEntry): boolean {
  return entry.entity === 'action' &&
    (entry.payload.action_id === 'revert_configmap' || entry.payload.type === 'revert_configmap')
}

export function auditTitle(entry: AuditLogEntry): string | null {
  if (!isConfigMapEntry(entry)) return eventTitle(entry.event)
  const { outcome, needs_inspection } = entry.payload
  const title = CONFIG_MAP_TITLES[entry.event] ?? eventTitle(entry.event)
  if (needs_inspection === true) return `${title ?? 'ConfigMap revert'} · Inspection required`
  if (outcome === 'indeterminate' || outcome === 'unknown') return 'ConfigMap revert outcome uncertain'
  return title
}

/** Keep the stored chain intact. Never expand arbitrary values or raw errors from a ConfigMap action. */
export function auditPayload(entry: AuditLogEntry): Record<string, unknown> {
  if (!isConfigMapEntry(entry)) return entry.payload
  const allowed = [
    'action_id', 'type', 'operation', 'target', 'attempted', 'rule', 'outcome', 'code',
    'configmap_restored', 'restart_confirmed', 'needs_inspection', 'previous_status', 'new_status',
    'job_id', 'approval_id', 'action_hash', 'expires_at', 'reason_len',
  ]
  return Object.fromEntries(Object.entries(entry.payload).filter(([key, value]) =>
    allowed.includes(key) && (value === null || ['string', 'number', 'boolean'].includes(typeof value)),
  ))
}
