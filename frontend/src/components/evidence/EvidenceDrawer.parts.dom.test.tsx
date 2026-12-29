// The six parts of the evidence drawer (DESIGN.md, Evidence drawer). Their sentences are in lib/explain.test.ts.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'

import { EvidenceDrawer } from '@/components/evidence/EvidenceDrawer'
import { queryKeys } from '@/lib/queries'
import { liveEvidence } from '@/test/liveEvidence'
import type { EvidenceItem, HypothesisView, Investigation } from '@/types/api'

const INV = 'inv-parts'
const run = {
  model: 'model-x',
  data_gaps: [],
  telemetry: {
    source: 'live', bundle_run_id: null, captured_at: null,
    window_start: '2026-12-13T11:36:00Z', window_end: '2026-12-13T12:32:00Z',
  },
} as Pick<Investigation, 'model' | 'telemetry' | 'data_gaps'>

type Cited = [role: 'for' | 'against', verification: string]
const hypothesis = (rank: number, id: string, [role, verification]: Cited) => {
  const citation = { evidence_id: id, claim: `the claim of ${rank} at 12:22:23Z`, verification }
  return {
    id: `h${rank}`, rank, suspected_service: 'payment', fault_category: 'deployment_regression',
    supporting_evidence: role === 'for' ? [citation] : [],
    contradicting_evidence: role === 'against' ? [citation] : [],
  } as unknown as HypothesisView
}

function show(id: string, cited: Cited[] = [], patch: Partial<EvidenceItem> = {}, withRun: typeof run | null = run) {
  const items = (liveEvidence as unknown as EvidenceItem[]).map((item) => (item.id === id ? { ...item, ...patch } : item))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(queryKeys.evidenceList(INV), items)
  const view = (evidenceId: string) => (
    <QueryClientProvider client={client}>
      <EvidenceDrawer
        evidenceId={evidenceId}
        investigationId={INV}
        hypotheses={cited.map((c, i) => hypothesis(i + 1, id, c))}
        run={withRun}
        focusRequest={0}
        onStep={() => {}}
        onClose={() => {}}
      />
    </QueryClientProvider>
  )
  const { rerender } = render(view(id))
  return { drawer: screen.getByRole('complementary', { name: 'Evidence detail' }), swap: (to: string) => rerender(view(to)) }
}

const part = (drawer: HTMLElement, title: string) =>
  within(drawer).getByRole('heading', { level: 3, name: title }).closest('section, details') as HTMLElement

it('has the six parts, in order, with the raw data closed', () => {
  const { drawer } = show('E-M-003', [['for', 'verified']])
  expect(within(drawer).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
    'What this shows', 'Why it matters', 'How we got it', 'How it was checked', 'What it does not prove', 'Raw data (times in IST)',
  ])
  expect(drawer.querySelector('details')!.open).toBe(false)
  expect(part(drawer, 'How we got it').textContent).toContain('13 Dec 2026, 17:06:00 to 18:02:00 IST')
})

describe('why it matters and how it was checked', () => {
  it('a verified claim: the model, IST times, and no claim that the sentence was checked', () => {
    const { drawer } = show('E-M-003', [['for', 'verified']])
    const why = part(drawer, 'Why it matters').textContent
    expect(why).toContain('Supportsthe main diagnosis: Hypothesis 1, payment')
    expect(why).toContain('the claim of 1 at 17:52:23 IST')
    expect(why).toContain('AI-written, by model-x')
    expect(part(drawer, 'How it was checked').textContent).toContain('The sentence itself was not checked.')
  })
  it('not verified', () => {
    const { drawer } = show('E-M-003', [['for', 'unverified']])
    expect(part(drawer, 'How it was checked').textContent).toContain('the check did not support using it')
  })
  it('contradicted: Against, and never "by the model"', () => {
    const { drawer } = show('E-M-003', [['against', 'contradicted']])
    const why = part(drawer, 'Why it matters').textContent
    expect(why).toContain('Against')
    expect(why).toContain('Written by the AI or by a fixed check')
    expect(why).not.toContain('model-x')
    expect(part(drawer, 'How it was checked').textContent).toContain('Counted against the answer')
  })
  it('a version split could be written by either', () => {
    const { drawer } = show('E-V-001', [['for', 'verified']])
    expect(part(drawer, 'Why it matters').textContent).toContain('Written by the AI or by a fixed check')
  })
  it('not cited', () => {
    const { drawer } = show('E-M-003')
    expect(part(drawer, 'Why it matters').textContent).toContain('No hypothesis cites this item.')
    expect(part(drawer, 'How it was checked').textContent).toContain('no check was made')
  })
  it('two hypotheses with different results get one each', () => {
    const { drawer } = show('E-M-003', [['for', 'verified'], ['against', 'contradicted']])
    const check = part(drawer, 'How it was checked').textContent
    expect(check).toContain('Hypothesis 1: Verified')
    expect(check).toContain('Hypothesis 2: Counted against the answer')
    expect(part(drawer, 'Why it matters').textContent).toContain('another cause')
  })
  it('no green outside the header badge', () => {
    const { drawer } = show('E-M-003', [['for', 'verified']])
    expect([...drawer.querySelectorAll('[class*="healthy"]')].every((el) => el.closest('header'))).toBe(true)
  })
})

describe('raw data', () => {
  it('says which times are converted, and leaves the query as recorded', () => {
    const query = 'x @ 2026-12-13T12:22:00Z'
    const { drawer } = show('E-M-003', [], { query })
    expect(within(drawer).getByText('Log lines and queries keep their original times.')).toBeTruthy()
    expect(drawer.querySelector('pre')!.textContent).toBe(query)
    expect(within(drawer).getByText('Start time').nextElementSibling!.textContent).toBe('13 Dec 2026, 17:43:00 IST')
  })
  it('a metric has a query to copy', async () => {
    const user = userEvent.setup()
    const write = vi.spyOn(navigator.clipboard, 'writeText')
    const { drawer } = show('E-M-003', [], { query: 'sum(rate(x[1m]))' })
    await user.click(within(drawer).getByText('Raw data (times in IST)'))
    expect(drawer.querySelector('details')!.open).toBe(true)
    await user.click(within(drawer).getByRole('button', { name: 'Copy query' }))
    expect(write).toHaveBeenCalledWith('sum(rate(x[1m]))')
  })
  it('other types have a lookup, not a query', () => {
    const { drawer } = show('E-T-002', [], { query: 'jaeger: trace 0ace' })
    expect(within(drawer).getByText('Lookup, as recorded')).toBeTruthy()
    expect(within(drawer).queryByText('Query')).toBeNull()
  })
  it('hides the source when there is none, and closes again for the next item', async () => {
    const { drawer, swap } = show('E-M-003')
    // "Source" once, under "How we got it": none beside the raw data.
    expect(within(drawer).getAllByText('Source')).toHaveLength(1)
    await userEvent.click(within(drawer).getByText('Raw data (times in IST)'))
    swap('E-V-001')
    expect(drawer.querySelector('details')!.open).toBe(false)
  })
})

it('says "not recorded" without a run', () => {
  const { drawer } = show('E-M-003', [['for', 'verified']], {}, null)
  expect(part(drawer, 'How we got it').textContent).toContain('not recorded')
  expect(part(drawer, 'Why it matters').textContent).toContain('AI-written, model not recorded')
  expect(drawer.textContent).not.toMatch(/undefined|null|NaN/)
})
