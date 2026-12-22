/**
 * The Signals tab's view of the evidence list: grouped by type, narrowed by filters that live in the URL,
 * with the groups that are open and the rows in view. Pure, so the page, the tab and the drawer agree on
 * what is visible.
 */

import { EVIDENCE_TYPES, SERVICES } from '@/types/domain'
import type { EvidenceItem, EvidenceType, HypothesisView, Service } from '@/types/api'

/** The order of the groups, and the one that starts closed. */
export const SIGNAL_GROUPS: readonly { type: EvidenceType; label: string; startsCollapsed: boolean }[] = [
  { type: 'change', label: 'Changes', startsCollapsed: false },
  { type: 'version_split', label: 'Version split', startsCollapsed: false },
  { type: 'log_cluster', label: 'Logs', startsCollapsed: false },
  { type: 'metric', label: 'Metrics', startsCollapsed: false },
  { type: 'trace', label: 'Traces', startsCollapsed: false },
  { type: 'k8s_event', label: 'Kubernetes events', startsCollapsed: true },
]

export interface SignalFilters {
  type: EvidenceType | null
  service: Service | null
  /** Only the items rank 1 cites, in support or against. */
  citedOnly: boolean
}

export const NO_FILTERS: SignalFilters = { type: null, service: null, citedOnly: false }

export const hasFilters = (filters: SignalFilters) =>
  filters.type !== null || filters.service !== null || filters.citedOnly

// ---- The URL: ?type=metric&service=payment&cited=1 ----------------------------------------------

export function readSignalFilters(params: URLSearchParams): SignalFilters {
  const type = params.get('type')
  const service = params.get('service')
  return {
    type: (EVIDENCE_TYPES as readonly string[]).includes(type ?? '') ? (type as EvidenceType) : null,
    service: (SERVICES as readonly string[]).includes(service ?? '') ? (service as Service) : null,
    citedOnly: params.get('cited') === '1',
  }
}

/** A copy of the parameters with the given filters set, or removed when cleared. The rest is kept. */
export function withSignalFilters(params: URLSearchParams, patch: Partial<SignalFilters>): URLSearchParams {
  const next = new URLSearchParams(params)
  const set = (name: string, value: string | null) => (value === null ? next.delete(name) : next.set(name, value))
  if ('type' in patch) set('type', patch.type ?? null)
  if ('service' in patch) set('service', patch.service ?? null)
  if ('citedOnly' in patch) set('cited', patch.citedOnly ? '1' : null)
  return next
}

// ---- What rank 1 cites --------------------------------------------------------------------------

export type Rank1Role = 'supports' | 'contradicts' | 'both'

/** The items the rank 1 hypothesis cites, and which way. Empty before the investigation has loaded. */
export function rank1Roles(hypotheses: readonly HypothesisView[] | undefined): Map<string, Rank1Role> {
  const roles = new Map<string, Rank1Role>()
  const top = hypotheses?.find((h) => h.rank === 1)
  for (const c of top?.supporting_evidence ?? []) roles.set(c.evidence_id, 'supports')
  for (const c of top?.contradicting_evidence ?? []) {
    roles.set(c.evidence_id, roles.has(c.evidence_id) ? 'both' : 'contradicts')
  }
  return roles
}

// ---- Groups -------------------------------------------------------------------------------------

export interface SignalGroup {
  type: EvidenceType
  label: string
  /** The rows that pass the filters. */
  items: EvidenceItem[]
  /** All rows of this type, before any filter: the heading says "2 of 3" when they differ. */
  total: number
}

/** Groups in the fixed order. A group with no rows to show is left out. Rows keep the list's order. */
export function groupSignals(
  items: readonly EvidenceItem[],
  filters: SignalFilters,
  roles: ReadonlyMap<string, Rank1Role>,
): SignalGroup[] {
  const passes = (item: EvidenceItem) =>
    (filters.type === null || item.type === filters.type) &&
    (filters.service === null || item.service === filters.service) &&
    (!filters.citedOnly || roles.has(item.id))

  return SIGNAL_GROUPS.map(({ type, label }) => ({
    type,
    label,
    items: items.filter((item) => item.type === type && passes(item)),
    total: items.filter((item) => item.type === type).length,
  })).filter((group) => group.items.length > 0)
}

/**
 * The groups showing their rows. By default every group but Kubernetes events. While a filter is on, every
 * group that has matches is open, so a match is never hidden. `overrides` holds what the reader chose.
 */
export function openGroups(
  groups: readonly SignalGroup[],
  filters: SignalFilters,
  overrides: Partial<Record<EvidenceType, boolean>>,
): Set<EvidenceType> {
  const filtered = hasFilters(filters)
  const open = new Set<EvidenceType>()
  for (const group of groups) {
    const startsCollapsed = SIGNAL_GROUPS.find((g) => g.type === group.type)?.startsCollapsed ?? false
    if (overrides[group.type] ?? (filtered || !startsCollapsed)) open.add(group.type)
  }
  return open
}

/** The IDs of the rows in view, top to bottom: what the drawer steps through. */
export function visibleSignalIds(groups: readonly SignalGroup[], open: ReadonlySet<EvidenceType>): string[] {
  return groups.filter((g) => open.has(g.type)).flatMap((g) => g.items.map((item) => item.id))
}
