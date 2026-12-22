// A log count at the cap reads "500+" only where the investigation's data gaps say the lines were capped.
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter, useSearchParams } from 'react-router'
import { describe, expect, it } from 'vitest'

import { SignalsTab } from '@/components/incident/SignalsTab'
import { useSignalsView } from '@/lib/useSignalsView'
import type { EvidenceItem } from '@/types/api'

const log = (id: string, service: string, count: number): EvidenceItem =>
  ({
    id,
    investigation_id: 'inv-1',
    type: 'log_cluster',
    service,
    ts_start: '2026-12-13T12:22:23Z',
    ts_end: '2026-12-13T12:25:33Z',
    summary: {
      data: { level: 'ERROR', is_new: true, examples: [], first_seen: '2026-12-13T12:22:23Z', count_window: count, count_prior_window: 0 },
      text: `New template 'failure ${id}'`,
    },
    query: '',
    source_url: null,
    verification: null,
  }) as EvidenceItem

const items = [log('E-L-001', 'payment', 500), log('E-L-002', 'payment', 120), log('E-L-003', 'gateway', 500)]

function Harness({ dataGaps }: { dataGaps?: string[] }) {
  const [params, setParams] = useSearchParams()
  const view = useSignalsView({ items, hypotheses: undefined, params, setParams, mapService: null, selectedEvidence: null })
  return (
    <SignalsTab
      investigationId="inv-1"
      query={{ items, isLoading: false, isError: false, error: null, refetch: () => {} }}
      citationsKnown
      view={view}
      mapService={null}
      onSelectEvidence={() => {}}
      dataGaps={dataGaps}
    />
  )
}

const countOf = (id: string) => {
  const row = screen.getByText(id).closest('tr')!
  const cells = within(row).getAllByRole('cell')
  const head = within(screen.getByRole('table', { name: 'Logs' })).getAllByRole('columnheader').map((h) => h.textContent)
  return cells[head.indexOf('Count')].textContent
}

const NOTE = 'error log lines capped at 500 for payment: counts are lower bounds'

describe('capped log counts', () => {
  it('shows 500+ for a capped service at the limit, and plain numbers elsewhere', () => {
    render(
      <MemoryRouter>
        <Harness dataGaps={['no cpu or memory metrics', NOTE]} />
      </MemoryRouter>,
    )
    expect(countOf('E-L-001')).toBe('500+')
    expect(countOf('E-L-002')).toBe('120')
    expect(countOf('E-L-003')).toBe('500')
  })

  it('shows plain 500 when no data gap says the lines were capped', () => {
    render(
      <MemoryRouter>
        <Harness dataGaps={['no cpu or memory metrics']} />
      </MemoryRouter>,
    )
    expect(countOf('E-L-001')).toBe('500')
    expect(screen.queryByText('500+')).toBeNull()
  })
})
