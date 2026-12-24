// The Evaluation page, built from the Dec 10 report: a plain-language result first, labelled rows, one row per
// failed run, and the report's details after the results. The API module is mocked: no request is sent.
import { render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import real from '../../../eval/reports/2026-12-10/results.json'
import { getEvalResults } from '@/lib/api'
import { validateEvalResults } from '@/lib/evalValidation'
import { EvaluationPage } from '@/pages/EvaluationPage'
import type { EvalResults } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  getEvalResults: vi.fn(),
}))

const report = (): EvalResults => {
  const checked = validateEvalResults(structuredClone(real))
  if (!checked.ok) throw new Error(checked.error)
  return checked.data
}

function setup() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <EvaluationPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const heading = (name: string | RegExp) => screen.getByRole('heading', { name })
const before = (a: HTMLElement, b: HTMLElement) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)

beforeEach(() => {
  vi.mocked(getEvalResults).mockReset()
  vi.mocked(getEvalResults).mockResolvedValue(report())
})

describe('the result, in plain language', () => {
  it('leads the page, before any table, and is built from the loaded report', async () => {
    setup()
    const lead = await screen.findByText(/put the right cause first in 6 of 11/)
    expect(lead.textContent).toContain('(55%)')
    expect(lead.textContent).toContain('1 of 11')
    expect(screen.getByText(/^Input tokens per run, on average/).textContent).toContain('11,260')
    expect(screen.getByText(/12 runs per system/).textContent).toContain('gemini-3.5-flash-lite')
    expect(screen.getByText(/small sample/i)).toBeTruthy()
    expect(before(lead, screen.getAllByRole('table')[0])).toBe(true)
  })

  it('says something different for a different report', async () => {
    const other = report()
    other.summary[0].top1.all = { correct: 10, total: 11 }
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    expect(await screen.findByText(/put the right cause first in 10 of 11/)).toBeTruthy()
  })
})

describe('names and terms', () => {
  it('uses full names, never the short codes on their own', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    expect(screen.queryByText('RT')).toBeNull()
    expect(screen.queryByText('B1')).toBeNull()
    expect(screen.getAllByText(/Raw-log baseline \(B1\)/).length).toBeGreaterThan(0)
    expect(screen.queryByText('RT prompt')).toBeNull()
  })

  it('explains Top-1, Top-3, dev, test and control, one line each', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const terms = within(screen.getByRole('region', { name: 'How to read this' }))
    for (const term of ['Top-1', 'Top-3', 'dev', 'test', 'control']) {
      const dt = terms.getByText(term, { selector: 'dt' })
      expect(dt.nextElementSibling?.tagName).toBe('DD')
      expect(dt.nextElementSibling?.textContent?.length).toBeGreaterThan(20)
      expect(dt.nextElementSibling?.textContent).not.toContain('\n')
    }
  })
})

describe('results by system', () => {
  it('has labelled rows instead of combined cells, with every number', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const table = screen.getByRole('table', { name: 'Results by system' })
    const cells = within(table).getAllByRole('cell').map((c) => c.textContent ?? '')
    expect(cells.filter((c) => /\d+\s*\/\s*\d+\s*\/\s*\d+/.test(c))).toEqual([])
    const rowOf = (label: string | RegExp) => within(within(table).getByRole('rowheader', { name: label }).closest('tr')!).getAllByRole('cell').map((c) => c.textContent)
    expect(rowOf('Failed API calls')).toEqual(['27', '1'])
    expect(rowOf('API calls')).toEqual(['39', '13'])
    expect(rowOf('Retries')).toEqual(['19', '1'])
    expect(rowOf(/Top-1.*all/)).toEqual(['6 of 11 (55%)', '1 of 11 (9%)'])
    expect(rowOf(/Top-1.*test/)).toEqual(['3 of 5 (60%)', '0 of 5 (0%)'])
    expect(rowOf('Invented citations')).toEqual(['0', '0'])
    expect(rowOf('No-cause control answered correctly')).toEqual(['1 of 1 (100%)', '0 of 1 (0%)'])
    expect(rowOf('Harmless change left alone')).toEqual(['0 of 1 (0%)', '0 of 1 (0%)'])
    expect(rowOf('False positives on controls')).toEqual(['1 of 2 (50%)', '1 of 2 (50%)'])
  })

  it('names the systems in the column headers', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const table = screen.getByRole('table', { name: 'Results by system' })
    const heads = within(table).getAllByRole('columnheader').map((h) => h.textContent)
    expect(heads[0]).toBe('Measure')
    expect(heads[1]).toContain('Hypocenter')
    expect(heads[2]).toContain('Raw-log baseline (B1)')
  })
})

describe('failures', () => {
  it('say how many runs failed, not how many entries there are', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    expect(heading(/Failures/).textContent).toMatch(/16 runs failed/)
    expect(screen.getByText(/5 for Hypocenter, 11 for Raw-log baseline \(B1\)/)).toBeTruthy()
  })

  it('show one row per run and system, with all its reasons together', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const list = screen.getByRole('list', { name: 'Failed runs' })
    const items = within(list).getAllByRole('listitem').filter((li) => li.parentElement === list)
    expect(items).toHaveLength(16)
    const mine = items.filter((li) => li.textContent?.includes('r-20261207-002') && li.textContent.includes('Hypocenter'))
    expect(mine).toHaveLength(1)
    const reasons = within(mine[0]).getAllByRole('listitem').map((li) => li.textContent)
    expect(reasons).toHaveLength(3)
    expect(reasons[2]).toContain('harmless change marked likely_causal')
  })

  it('list our own misses before the baseline’s', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const list = screen.getByRole('list', { name: 'Failed runs' })
    const items = within(list).getAllByRole('listitem').filter((li) => li.parentElement === list)
    const systems = items.map((li) => (li.textContent?.includes('Hypocenter') ? 'ours' : 'baseline'))
    expect(systems).toEqual([...Array(5).fill('ours'), ...Array(11).fill('baseline')])
  })

  it('are never collapsed', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const section = screen.getByRole('region', { name: /Failures/ })
    expect(section.querySelector('details, [aria-expanded]')).toBeNull()
    expect(within(section).queryByRole('button')).toBeNull()
  })

  it('wrap long strings anywhere', async () => {
    const longer = report()
    longer.failures[0].detail = 'x'.repeat(200)
    vi.mocked(getEvalResults).mockResolvedValue(longer)
    setup()
    const long = await screen.findByText('x'.repeat(200))
    expect(long.className).toMatch(/wrap-anywhere/)
  })
})

describe('order of the page', () => {
  it('puts the report details after the results, failures and runs', async () => {
    setup()
    await screen.findByText(/put the right cause first/)
    const details = heading('Report details')
    for (const name of ['Results by system', /^Failures/, /^Runs/]) {
      expect(before(heading(name), details)).toBe(true)
    }
    const section = within(details.closest('section')!)
    expect(section.getByText('3f798fe')).toBeTruthy()
    expect(section.getByText('210,000')).toBeTruthy()
    expect(section.getByText(/investigate_v1/)).toBeTruthy()
  })
})

describe('loading, empty and error are different', () => {
  it('says it is loading', () => {
    vi.mocked(getEvalResults).mockReturnValue(new Promise(() => {}))
    setup()
    expect(screen.getByText('Loading evaluation results…')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByText(/does not serve evaluation results/)).toBeNull()
  })

  it('says there is no report, and how to open one', async () => {
    vi.mocked(getEvalResults).mockResolvedValue(null)
    setup()
    expect(await screen.findByText(/does not serve evaluation results/)).toBeTruthy()
    expect(screen.queryByText('Loading evaluation results…')).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows the error as an alert with a way to try again', async () => {
    vi.mocked(getEvalResults).mockRejectedValue(new Error('Invalid bundled evaluation report'))
    setup()
    expect((await screen.findByRole('alert')).textContent).toContain('Invalid bundled evaluation report')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByText('Loading evaluation results…')).toBeNull()
  })
})
