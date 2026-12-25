/**
 * The Signals tab's state, kept where the drawer can read it too. The filters live in the URL (type,
 * service, cited); what the reader opened or closed lives here. Everything else is derived in render.
 */

import { useMemo, useState } from 'react'

import {
  groupSignals,
  openGroups,
  rank1Roles,
  readSignalFilters,
  visibleSignalIds,
  withSignalFilters,
  type SignalFilters,
} from '@/lib/signals'
import type { EvidenceItem, EvidenceType, HypothesisView, Service } from '@/types/api'

interface Options {
  /** The investigation's whole evidence list, once loaded. */
  items: readonly EvidenceItem[] | undefined
  /** Rank 1's citations come from here. Undefined until the investigation has loaded. */
  hypotheses: readonly HypothesisView[] | undefined
  params: URLSearchParams
  setParams: (change: (prev: URLSearchParams) => URLSearchParams) => void
  /** The service picked on the map. It wins over the service in the URL while it is set. */
  mapService: Service | null
  /** The item open in the drawer: its group opens if it is closed. */
  selectedEvidence: string | null
}

export function useSignalsView({ items, hypotheses, params, setParams, mapService, selectedEvidence }: Options) {
  const urlFilters = readSignalFilters(params)
  const { type, citedOnly } = urlFilters
  const service = mapService ?? urlFilters.service
  const filters = useMemo<SignalFilters>(() => ({ type, service, citedOnly }), [type, service, citedOnly])

  const roles = useMemo(() => rank1Roles(hypotheses), [hypotheses])
  const groups = useMemo(() => (items ? groupSignals(items, filters, roles) : []), [items, filters, roles])

  // What the reader opened or closed. Changing a filter forgets it, so a match is never left hidden.
  const [overrides, setOverrides] = useState<Partial<Record<EvidenceType, boolean>>>({})
  const filterKey = `${filters.type}|${filters.service}|${filters.citedOnly}`
  const [seenFilterKey, setSeenFilterKey] = useState(filterKey)
  let effective = overrides
  if (seenFilterKey !== filterKey) {
    setSeenFilterKey(filterKey)
    setOverrides({})
    effective = {}
  }

  // An item opened elsewhere (the Diagnosis table, a link) opens its group once, if it is in view otherwise.
  const [revealedFor, setRevealedFor] = useState<string | null>(null)
  if (items && selectedEvidence !== revealedFor) {
    setRevealedFor(selectedEvidence)
    const group = groups.find((g) => g.items.some((item) => item.id === selectedEvidence))
    if (group && !openGroups(groups, filters, effective).has(group.type)) {
      effective = { ...effective, [group.type]: true }
      setOverrides(effective)
    }
  }

  const open = openGroups(groups, filters, effective)

  return {
    filters,
    /** What the URL says, without the map's service: what the service select shows when the map is not set. */
    urlFilters,
    roles,
    groups,
    open,
    /** The rows in view, top to bottom. */
    visibleIds: visibleSignalIds(groups, open),
    setFilters: (patch: Partial<SignalFilters>) => setParams((prev) => withSignalFilters(prev, patch)),
    toggleGroup: (type: EvidenceType) => setOverrides({ ...effective, [type]: !open.has(type) }),
  }
}

export type SignalsView = ReturnType<typeof useSignalsView>
