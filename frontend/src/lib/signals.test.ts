import { describe, expect, it } from 'vitest'

import {
  groupSignals,
  hasFilters,
  openGroups,
  rank1Roles,
  readSignalFilters,
  SIGNAL_GROUPS,
  visibleSignalIds,
  withSignalFilters,
  NO_FILTERS,
  type SignalFilters,
} from '@/lib/signals'
import { liveEvidence, liveRank1Supporting } from '@/test/liveEvidence'
import type { HypothesisView, VerifiedCitation } from '@/types/api'

const roles = rank1Roles([
  {
    rank: 1,
    supporting_evidence: liveRank1Supporting.map((id) => ({ evidence_id: id, verification: 'verified' })),
    contradicting_evidence: [{ evidence_id: 'E-M-016', verification: 'contradicted' }],
  },
  { rank: 2, supporting_evidence: [{ evidence_id: 'E-K-001', verification: 'verified' }], contradicting_evidence: [] },
] as unknown as HypothesisView[])

const filters = (patch: Partial<SignalFilters> = {}): SignalFilters => ({ ...NO_FILTERS, ...patch })
const ids = (rows: { id: string }[]) => rows.map((row) => row.id)

describe('groups', () => {
  it('come in the order changes, version split, logs, metrics, traces, Kubernetes events', () => {
    expect(SIGNAL_GROUPS.map((g) => g.type)).toEqual([
      'change',
      'version_split',
      'log_cluster',
      'metric',
      'trace',
      'k8s_event',
    ])
    expect(SIGNAL_GROUPS.map((g) => g.label)).toEqual([
      'Changes',
      'Version split',
      'Logs',
      'Metrics',
      'Traces',
      'Kubernetes events',
    ])
  })

  it('hold the rows of their type, in the list order, whatever order the list arrives in', () => {
    const shuffled = [...liveEvidence].reverse()
    const groups = groupSignals(shuffled, NO_FILTERS, roles)
    expect(groups.map((g) => g.type)).toEqual(['change', 'version_split', 'log_cluster', 'metric', 'trace', 'k8s_event'])
    expect(ids(groups[2].items)).toEqual(['E-L-003', 'E-L-002', 'E-L-001'])
    expect(groups.every((g) => g.items.every((item) => item.type === g.type))).toBe(true)
  })

  it('count their rows', () => {
    const groups = groupSignals(liveEvidence, NO_FILTERS, roles)
    expect(groups.map((g) => [g.type, g.items.length, g.total])).toEqual([
      ['change', 1, 1],
      ['version_split', 1, 1],
      ['log_cluster', 3, 3],
      ['metric', 4, 4],
      ['trace', 2, 2],
      ['k8s_event', 3, 3],
    ])
  })

  it('leave out a type with no rows', () => {
    const noTraces = liveEvidence.filter((item) => item.type !== 'trace')
    expect(groupSignals(noTraces, NO_FILTERS, roles).map((g) => g.type)).not.toContain('trace')
  })

  it('narrow to the type filter, and keep the unfiltered total for the heading', () => {
    const groups = groupSignals(liveEvidence, filters({ type: 'metric' }), roles)
    expect(groups.map((g) => g.type)).toEqual(['metric'])
    expect(groups[0].total).toBe(4)
  })

  it('narrow to the service filter', () => {
    const groups = groupSignals(liveEvidence, filters({ service: 'gateway' }), roles)
    expect(groups.flatMap((g) => g.items).every((item) => item.service === 'gateway')).toBe(true)
    const logs = groups.find((g) => g.type === 'log_cluster')
    expect([logs?.items.length, logs?.total]).toEqual([1, 3])
  })

  it('is empty when no row matches', () => {
    expect(groupSignals(liveEvidence, filters({ service: 'inventory' }), roles)).toEqual([])
  })
})

describe('cited only', () => {
  it('keeps the rows rank 1 supports or contradicts, and no others', () => {
    const groups = groupSignals(liveEvidence, filters({ citedOnly: true }), roles)
    expect(groups.flatMap((g) => ids(g.items)).sort()).toEqual(['E-C-001', 'E-L-003', 'E-M-016', 'E-T-002', 'E-V-001'])
  })

  it('ignores what other hypotheses cite', () => {
    // E-K-001 is cited by rank 2 only.
    expect(roles.has('E-K-001')).toBe(false)
    const groups = groupSignals(liveEvidence, filters({ citedOnly: true }), roles)
    expect(groups.find((g) => g.type === 'k8s_event')).toBeUndefined()
  })

  it('says how each row bears on rank 1', () => {
    expect(roles.get('E-L-003')).toBe('supports')
    expect(roles.get('E-M-016')).toBe('contradicts')
    const both = rank1Roles([
      {
        rank: 1,
        supporting_evidence: [{ evidence_id: 'E-C-001' } as VerifiedCitation],
        contradicting_evidence: [{ evidence_id: 'E-C-001' } as VerifiedCitation],
      },
    ] as unknown as HypothesisView[])
    expect(both.get('E-C-001')).toBe('both')
  })

  it('combines with the type filter', () => {
    const groups = groupSignals(liveEvidence, filters({ citedOnly: true, type: 'log_cluster' }), roles)
    expect(groups.flatMap((g) => ids(g.items))).toEqual(['E-L-003'])
  })
})

describe('which groups are open', () => {
  const all = groupSignals(liveEvidence, NO_FILTERS, roles)

  it('starts with Kubernetes events collapsed and every other group open', () => {
    const open = openGroups(all, NO_FILTERS, {})
    expect([...open].sort()).toEqual(['change', 'log_cluster', 'metric', 'trace', 'version_split'])
  })

  it('opens a collapsed group when a filter matches rows in it', () => {
    for (const patch of [{ type: 'k8s_event' }, { service: 'payment' }] as const) {
      const f = filters(patch)
      expect(openGroups(groupSignals(liveEvidence, f, roles), f, {}).has('k8s_event')).toBe(true)
    }
  })

  it('has nothing to open when a filter matches no row in the group', () => {
    const f = filters({ citedOnly: true })
    const groups = groupSignals(liveEvidence, f, roles)
    expect(groups.some((g) => g.type === 'k8s_event')).toBe(false)
    expect(openGroups(groups, f, {}).has('k8s_event')).toBe(false)
  })

  it('lets the reader open and close a group, whatever the default', () => {
    expect(openGroups(all, NO_FILTERS, { k8s_event: true }).has('k8s_event')).toBe(true)
    expect(openGroups(all, NO_FILTERS, { metric: false }).has('metric')).toBe(false)
  })

  it('shows the rows of the open groups, in group order', () => {
    const open = openGroups(all, NO_FILTERS, {})
    expect(visibleSignalIds(all, open)).toEqual([
      'E-C-001',
      'E-V-001',
      'E-L-001',
      'E-L-002',
      'E-L-003',
      'E-M-001',
      'E-M-003',
      'E-M-004',
      'E-M-016',
      'E-T-001',
      'E-T-002',
    ])
  })

  it('includes the collapsed group once it is open', () => {
    const open = openGroups(all, NO_FILTERS, { k8s_event: true })
    expect(visibleSignalIds(all, open).slice(-3)).toEqual(['E-K-001', 'E-K-002', 'E-K-003'])
  })
})

describe('filters in the URL', () => {
  it('read type, service and cited', () => {
    const f = readSignalFilters(new URLSearchParams('tab=signals&type=trace&service=payment&cited=1'))
    expect(f).toEqual({ type: 'trace', service: 'payment', citedOnly: true })
  })

  it('treat a value that is not one of ours as no filter', () => {
    const f = readSignalFilters(new URLSearchParams('type=nope&service=db2&cited=yes'))
    expect(f).toEqual(NO_FILTERS)
    expect(hasFilters(f)).toBe(false)
  })

  it('write one change and keep the rest of the query', () => {
    const next = withSignalFilters(new URLSearchParams('tab=signals&ev=E-C-001'), { type: 'metric' })
    expect(next.toString()).toBe('tab=signals&ev=E-C-001&type=metric')
    const more = withSignalFilters(next, { citedOnly: true, service: 'order' })
    expect(readSignalFilters(more)).toEqual({ type: 'metric', service: 'order', citedOnly: true })
  })

  it('remove a parameter when its filter is cleared', () => {
    const start = new URLSearchParams('type=metric&service=order&cited=1&tab=signals')
    const next = withSignalFilters(start, { type: null, service: null, citedOnly: false })
    expect(next.toString()).toBe('tab=signals')
  })
})
