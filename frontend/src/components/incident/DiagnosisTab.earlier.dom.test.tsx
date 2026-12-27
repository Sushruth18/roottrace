// A re-run that ends without an answer: the failure first, then the earlier run's answer, labelled and
// read-only (DESIGN.md, "Failed re-run").
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { DiagnosisTab } from '@/components/incident/DiagnosisTab'
import { s7IncidentSummary, s7Investigation } from '@/mocks/s7'
import type { Investigation, InvestigationSummary } from '@/types/api'

const earlier: Investigation = { ...s7Investigation, started_at: '2026-12-05T14:13:00Z' }
const failed: Investigation = {
  ...s7Investigation,
  id: 'INV-0002',
  status: 'failed',
  error: 'loki query timed out after 3 attempts',
  started_at: '2026-12-05T14:18:00Z',
  hypotheses: [],
  summary: null,
  model: null,
  evidence_ids: [],
  llm_calls: [],
}

function mount(props: {
  investigation: Investigation
  earlier?: Investigation | null
  onSelectEarlierEvidence?: () => void
  runs?: InvestigationSummary[]
}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <DiagnosisTab
        incident={s7IncidentSummary}
        selectedService={null}
        onSelectService={() => {}}
        onClearServiceFilter={() => {}}
        onSelectEvidence={() => {}}
        onOpenActions={() => {}}
        {...props}
      />
    </QueryClientProvider>,
  )
}

const failure = () => screen.getByRole('region', { name: 'Investigation failed' })
const earlierCard = () => screen.queryByRole('article', { name: 'Earlier answer, hypothesis 1' })

describe('a failed re-run with an earlier answer', () => {
  it('shows the failure first, then the earlier answer', () => {
    mount({ investigation: failed, earlier })
    const card = earlierCard() as HTMLElement
    expect(card).toBeTruthy()
    expect(failure().compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(failure()).getByText('loki query timed out after 3 attempts')).toBeTruthy()
  })

  it('labels it as from the earlier run, with that run\'s start time', () => {
    mount({ investigation: failed, earlier })
    const label = within(earlierCard() as HTMLElement).getByText(/^From the earlier run/)
    expect(label.textContent).toBe('From the earlier run, started 5 Dec 2026, 19:43:00 IST')
  })

  it('has no review or approval controls', () => {
    mount({ investigation: failed, earlier })
    const card = within(earlierCard() as HTMLElement)
    expect(card.queryByRole('button', { name: 'Review' })).toBeNull()
    expect(card.queryByRole('button', { name: /^Confirm|^Correct|^Reject|^Approve/ })).toBeNull()
    expect((earlierCard() as HTMLElement).querySelector('[data-review-block]')).toBeNull()
  })

  it("keeps the earlier run's \"What we don't know\" and opens its evidence through its own handler", async () => {
    const onSelectEarlierEvidence = vi.fn()
    mount({ investigation: failed, earlier, onSelectEarlierEvidence })
    const unknowns = screen.getByRole('region', { name: "What we don't know" })
    expect(within(unknowns).getByText(LABEL)).toBeTruthy()
    const proof = screen.getByRole('region', { name: 'The proof' })
    expect(within(proof).getByText(LABEL)).toBeTruthy()
    await userEvent.click(within(proof).getByRole('button', { name: /^E-C-002 ?Change/ }))
    expect(onSelectEarlierEvidence).toHaveBeenCalledWith('E-C-002', 'verified', expect.any(HTMLElement))
  })

  it('does not claim the earlier answer is the current one: no "Hypothesis 1" answer tile', () => {
    mount({ investigation: failed, earlier })
    expect(screen.queryByRole('article', { name: 'Hypothesis 1' })).toBeNull()
  })
})

describe('without an earlier answer', () => {
  it('shows only the failure', () => {
    mount({ investigation: failed, earlier: null })
    expect(failure()).toBeTruthy()
    expect(earlierCard()).toBeNull()
  })

  it('ignores an earlier run that had no hypotheses', () => {
    mount({ investigation: failed, earlier: { ...earlier, hypotheses: [] } })
    expect(earlierCard()).toBeNull()
  })
})

describe('a run with its own answer', () => {
  it('never shows an earlier one', () => {
    mount({ investigation: s7Investigation, earlier })
    expect(screen.getByRole('article', { name: 'Hypothesis 1' })).toBeTruthy()
    expect(earlierCard()).toBeNull()
  })
})

const LABEL = 'From the earlier run, started 5 Dec 2026, 19:43:00 IST'
const mapTile = () => screen.getByRole('region', { name: 'Service map' })
const actionTile = () => screen.getByRole('region', { name: /^Suggested fix/ })

describe('what still comes from the earlier run', () => {
  // The map is a lazy chunk. On a cold run its first import can take longer than findBy waits (1 s), so it
  // is loaded before these tests: React.lazy then resolves at once and the tests wait for the map itself.
  beforeAll(async () => {
    await import('@/components/incident/ServiceMap')
  })

  it("labels the map's likely origin with the earlier answer's wording and time", async () => {
    mount({ investigation: failed, earlier })
    const map = mapTile()
    expect(await within(map).findByText(LABEL)).toBeTruthy()
    // The origin drawn is the earlier answer's service, and the drawing says where it is from.
    const graph = await within(map).findByRole('group', { name: /^Service map:/ })
    expect(graph.getAttribute('aria-label')).toMatch(/payment is the likely origin, from the earlier run, started 5 Dec 2026, 19:43:00 IST\./)
  })

  it('labels the proposed action, which the earlier run proposed', async () => {
    mount({ investigation: failed, earlier })
    expect(await within(actionTile()).findByText(LABEL)).toBeTruthy()
  })

  it('draws no origin and labels no map when the failed re-run has no earlier answer', async () => {
    mount({ investigation: failed, earlier: null })
    const graph = await within(mapTile()).findByRole('group', { name: /^Service map:/ })
    expect(graph.getAttribute('aria-label')).toMatch(/No likely origin yet\./)
    expect(within(mapTile()).queryByText(/From the earlier run/)).toBeNull()
  })

  it('still labels an action from an older run, with that run\'s time', async () => {
    const runs: InvestigationSummary[] = [
      { id: failed.id, status: 'failed', mode: 'live', started_at: failed.started_at, finished_at: null },
      { id: s7Investigation.id, status: 'done', mode: 'live', started_at: '2026-12-04T09:00:00Z', finished_at: null },
    ]
    mount({ investigation: failed, earlier: null, runs })
    expect(await within(actionTile()).findByText('From the earlier run, started 4 Dec 2026, 14:30:00 IST')).toBeTruthy()
  })

  it('labels nothing when the run has its own answer', async () => {
    mount({ investigation: s7Investigation, earlier })
    await screen.findByRole('heading', { name: 'Suggested fix: roll back payment' })
    await within(mapTile()).findByRole('group', { name: /^Service map:/ })
    expect(screen.queryByText(/From the earlier run/)).toBeNull()
  })
})
