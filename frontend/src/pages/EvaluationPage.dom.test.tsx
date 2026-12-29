// The Evaluation page: the score first, then what it got wrong, every number, and the report's details at the end.
// Everything comes from the loaded report. The API module is mocked: no request is sent.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getEvalResults } from '@/lib/api'
import { EvaluationPage } from '@/pages/EvaluationPage'
import { realReport, reportWithAttempts, reportWithModelFreeBaseline, reportWithoutMisses, reportWithSystems, summaryOf } from '@/test/evalFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  getEvalResults: vi.fn(),
}))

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
  vi.mocked(getEvalResults).mockResolvedValue(realReport())
})

const loaded = () => screen.findByRole('region', { name: 'Score' })
const showAll = () => userEvent.setup().click(screen.getByRole('button', { name: 'Show all measures' }))
const cards = () => within(screen.getByRole('list', { name: /^Right (on the first answer|answers)$/ })).getAllByRole('listitem')
const squares = (card: HTMLElement) => [...card.querySelectorAll('[data-square]')].map((s) => s.getAttribute('data-square'))

describe('the score', () => {
  it('leads the page, before any table, and is built from the loaded report', async () => {
    setup()
    const score = await loaded()
    expect(screen.getByRole('heading', { level: 1, name: 'How often is it right?' })).toBeTruthy()
    expect(document.title).toBe('Evaluation – Hypocenter')
    expect(score.textContent).toContain('asked for the cause of 11 recorded failures')
    expect(score.textContent).toContain('one run moves a score by about 9 points')
    const [ours, theirs] = cards()
    expect(ours.textContent).toContain('Hypocenter')
    expect(ours.textContent).toContain('55%')
    expect(ours.textContent).toContain('6 of 11')
    expect(theirs.textContent).toContain('The same AI')
    expect(theirs.textContent).toContain('given only the error logs and the alerts')
    expect(theirs.textContent).toContain('1 of 11')
    expect(before(score, screen.getAllByRole('table')[0])).toBe(true)
  })

  it('has one square per run with a known cause, filled when the answer was right, and says it in words too', async () => {
    setup()
    await loaded()
    const [ours, theirs] = cards()
    expect(squares(ours)).toEqual([...Array(6).fill('right'), ...Array(5).fill('wrong')])
    expect(squares(theirs)).toEqual([...Array(1).fill('right'), ...Array(10).fill('wrong')])
    expect(ours.querySelector('[data-square]')!.closest('[aria-hidden="true"]')).toBeTruthy()
  })

  it('says something different for a different report', async () => {
    const other = realReport()
    summaryOf(other, 'RT').top1.all = { correct: 19, total: 20 }
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    const score = await loaded()
    expect(score.textContent).toContain('cause of 20 recorded failures')
    expect(score.textContent).toContain('about 5 points')
    expect(cards()[0].textContent).toContain('19 of 20')
    expect(squares(cards()[0])).toHaveLength(20)
  })

  it.each([1, 2, 3, 4] as const)('has a card and a column for each of %i systems', async (count) => {
    vi.mocked(getEvalResults).mockResolvedValue(reportWithSystems(count))
    setup()
    const score = await loaded()
    expect(cards()).toHaveLength(count)
    expect(score.querySelector('[data-systems]')!.getAttribute('data-systems')).toBe(String(count))
    const table = screen.getByRole('table', { name: 'Results by system' })
    expect(within(table).getAllByRole('columnheader')).toHaveLength(count + 1)
    for (const row of within(table).getAllByRole('row').slice(1)) {
      const cells = within(row).getAllByRole('cell')
      expect(cells).toHaveLength(count)
      // On a phone the headings are off screen, so each value says whose it is.
      for (const cell of cells) expect(cell.getAttribute('data-label')).toBeTruthy()
    }
    if (count === 4) {
      expect(cards().map((c) => c.textContent?.match(/\d+ of \d+/)?.[0])).toEqual(['6 of 11', '1 of 11', '3 of 11', '4 of 11'])
      expect(cards()[2].textContent).toContain('Loudest service (simple rule)')
      expect(cards()[2].textContent).toContain('other-model-1')
    }
  })

  it('does not call the baseline "the same AI" when it ran on another model', async () => {
    const other = realReport()
    summaryOf(other, 'B1').models = ['some-other-model']
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    await loaded()
    expect(screen.queryByText(/The same AI/)).toBeNull()
    expect(cards()[1].textContent).toContain('Raw-log baseline (B1)')
    expect(cards()[1].textContent).toContain('some-other-model')
  })

  it('gives no score when no run had a known cause', async () => {
    const none = realReport()
    for (const s of none.summary) s.top1.all = { correct: 0, total: 0 }
    vi.mocked(getEvalResults).mockResolvedValue(none)
    setup()
    const score = await loaded()
    expect(score.textContent).toContain('no runs with a known cause')
    expect(score.textContent).not.toMatch(/NaN|Infinity/)
  })

  it('counts recorded failures, not answers, when each run was answered several times', async () => {
    vi.mocked(getEvalResults).mockResolvedValue(reportWithAttempts(3))
    setup()
    const score = await loaded()
    expect(score.textContent).toContain('cause of 11 recorded failures, 3 times each')
    expect(score.textContent).toContain('about 9 points')
    expect(cards()[0].textContent).toContain('18 of 33')
    expect(squares(cards()[0])).toHaveLength(33)
  })
})

describe('a baseline that calls no model, beside systems with three attempts', () => {
  beforeEach(() => vi.mocked(getEvalResults).mockResolvedValue(reportWithModelFreeBaseline()))

  it('does not say it was asked three times, or that it ran on a model', async () => {
    setup()
    const score = await loaded()
    expect(score.textContent).toContain('11 recorded failures, up to 3 times each')
    expect(cards()[2].textContent).toBe('Loudest service (simple rule)0%0 of 1111 recordings, one try each')
    expect(screen.getByText('12 runs each, up to 3 attempts per run, on gemini-3.5-flash-lite, 10 Dec 2026.')).toBeTruthy()
    const failed = within(screen.getByRole('list', { name: 'Failed runs' })).getAllByRole('listitem').filter((li) => li.textContent?.includes('Loudest service'))
    expect(failed.length).toBeGreaterThan(0)
    for (const li of failed) expect(li.textContent).not.toMatch(/attempt/)
  })

  it('shows "n/a" for measures that do not apply', async () => {
    setup()
    await loaded()
    await showAll()
    const table = within(screen.getByRole('table', { name: 'Results by system' }))
    const last = (label: string) => within(table.getByRole('rowheader', { name: label }).closest('tr')!).getAllByRole('cell')[2].textContent
    for (const label of ['Blamed something on a control run', 'No-cause control answered correctly', 'Harmless change left alone', 'False positives on controls', 'Controls left unanswered']) {
      expect(last(label), label).toBe('n/a')
    }
  })
})

describe('what it got wrong', () => {
  const misses = () => screen.getByRole('region', { name: /it got wrong/ })

  it('groups the runs by their real cause, with the count from the report', async () => {
    setup()
    await loaded()
    expect(heading('The five it got wrong')).toBeTruthy()
    const groups = within(misses()).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(groups).toEqual(['3Slow connections', '2Memory running out'])
  })

  it('says for each run what was answered, what it was, and the report’s own reasons, word for word', async () => {
    setup()
    await loaded()
    const run = within(misses()).getByText('r-20261207-002').closest('li')!
    expect(run.textContent).toContain('Answered bad release on catalog, it was slow connections on payment.')
    for (const f of realReport().failures.filter((f) => f.system === 'RT' && f.run_id === 'r-20261207-002')) {
      expect(within(run).getByText(f.detail)).toBeTruthy()
    }
    expect(within(misses()).getByText('r-20261206-008').closest('li')!.textContent).toContain(
      'Answered failing pod on order, it was memory running out on order.',
    )
    expect(within(misses()).getAllByText(/^r-/)).toHaveLength(5)
  })

  it('says there was no answer when there was none', async () => {
    const other = realReport()
    const run = other.runs.find((r) => r.system === 'RT' && r.run_id === 'r-20261206-008')!
    run.answer = null
    run.status = 'failed'
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    await loaded()
    expect(within(misses()).getByText('r-20261206-008').closest('li')!.textContent).toContain(
      'No answer, it was memory running out on order.',
    )
  })

  it('shows a category it has no plain name for in the report’s own word', async () => {
    const other = realReport()
    for (const run of other.runs) if (run.truth?.categories[0] === 'memory_exhaustion') run.truth.categories = ['disk_full']
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    await loaded()
    expect(within(misses()).getByRole('heading', { name: /Disk full/ })).toBeTruthy()
  })

  it('says so when it got every one right, and lists nothing', async () => {
    vi.mocked(getEvalResults).mockResolvedValue(reportWithoutMisses())
    setup()
    await loaded()
    expect(heading('It got every one right.')).toBeTruthy()
    expect(screen.queryByRole('region', { name: /it got wrong/ })).toBeNull()
    expect(squares(cards()[0])).toEqual(Array(11).fill('right'))
  })

  it('counts one miss as one', async () => {
    const other = realReport()
    const wrong = other.runs.filter((r) => r.system === 'RT' && r.correct_top1 === false)
    for (const run of wrong.slice(1)) run.correct_top1 = true
    summaryOf(other, 'RT').top1.all = { correct: 10, total: 11 }
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    await loaded()
    expect(heading('The one it got wrong')).toBeTruthy()
  })

  it('tells answers from runs when each run was answered several times', async () => {
    vi.mocked(getEvalResults).mockResolvedValue(reportWithAttempts(2))
    setup()
    await loaded()
    expect(heading('The ten answers it got wrong')).toBeTruthy()
    expect(within(misses()).getAllByText(/attempt 2 of 2/)).toHaveLength(5)
  })
})

describe('names and terms', () => {
  it('uses full names, never the short codes on their own', async () => {
    setup()
    await loaded()
    expect(screen.queryByText('RT')).toBeNull()
    expect(screen.queryByText('B1')).toBeNull()
    expect(screen.getAllByText(/Raw-log baseline \(B1\)/).length).toBeGreaterThan(0)
    expect(screen.queryByText('RT prompt')).toBeNull()
  })

  it('explains Top-1, Top-3, dev, test and control, one line each', async () => {
    setup()
    await loaded()
    const terms = within(screen.getByRole('region', { name: 'How to read this' }))
    for (const term of ['Top-1', 'Top-3', 'dev', 'test', 'control']) {
      const dt = terms.getByText(term, { selector: 'dt' })
      expect(dt.nextElementSibling?.tagName).toBe('DD')
      expect(dt.nextElementSibling?.textContent?.length).toBeGreaterThan(20)
      expect(dt.nextElementSibling?.textContent).not.toContain('\n')
    }
  })
})

describe('every number', () => {
  const table = () => screen.getByRole('table', { name: 'Results by system' })
  const rows = () =>
    within(table())
      .getAllByRole('row')
      .slice(1)
      .map((row) => [within(row).getByRole('rowheader').textContent, ...within(row).getAllByRole('cell').map((c) => c.textContent)])

  it('shows six rows first, and the rest on request', async () => {
    setup()
    await loaded()
    expect(rows()).toEqual([
      ['Right cause first', '6 of 11', '1 of 11'],
      ['Right service, cause may differ', '8 of 11', '6 of 11'],
      ['Made-up evidence shown', '0', 'Not checked'],
      ['Blamed something on a control run', '1 of 2', '1 of 2'],
      ['Input tokens per run, median', '11,574', '68,890'],
      ['Cost per investigation, median', '$0.0052', '$0.0221'],
    ])
    expect(screen.getByRole('button', { name: 'Show all measures' }).getAttribute('aria-expanded')).toBe('false')
    await showAll()
    const fewer = screen.getByRole('button', { name: 'Show fewer measures' })
    expect(fewer.getAttribute('aria-expanded')).toBe('true')
    expect(within(table()).getAllByRole('row').length).toBeGreaterThan(40)
    await userEvent.setup().click(fewer)
    expect(rows()).toHaveLength(6)
  })

  it('says how many runs, on which model and when, from the report', async () => {
    setup()
    await loaded()
    expect(screen.getByText('12 runs each, one attempt per run, on gemini-3.5-flash-lite, 10 Dec 2026.')).toBeTruthy()
  })

  it('says each system’s own number of runs when they differ', async () => {
    const other = reportWithAttempts(2)
    other.runs = other.runs.filter((r) => !(r.system === 'B1' && r.run_id === 'r-20261205-001'))
    vi.mocked(getEvalResults).mockResolvedValue(other)
    setup()
    await loaded()
    expect(screen.getByText(/^Hypocenter 12, Raw-log baseline \(B1\) 11 runs, 2 attempts per run, on/)).toBeTruthy()
  })

  it('keeps the human check of citations', async () => {
    setup()
    await loaded()
    const check = screen.getByRole('region', { name: 'Human check of citations' })
    expect(check.textContent).toContain('20 of 20')
    expect(check.textContent).toContain('16 support the claim')
    expect(check.textContent).toContain('4 partly')
    expect(check.textContent).toContain('0 do not')
  })

  it('has labelled rows instead of combined cells, with every number', async () => {
    setup()
    await loaded()
    await showAll()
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
    await loaded()
    const table = screen.getByRole('table', { name: 'Results by system' })
    const heads = within(table).getAllByRole('columnheader').map((h) => h.textContent)
    expect(heads[0]).toBe('Measure')
    expect(heads[1]).toContain('Hypocenter')
    expect(heads[2]).toContain('Error logs and alerts only')
    expect(heads[2]).toContain('Raw-log baseline (B1)')
  })
})

describe('failures', () => {
  it('say how many runs failed, not how many entries there are', async () => {
    setup()
    await loaded()
    expect(heading(/Failures/).textContent).toMatch(/16 runs failed/)
    expect(screen.getByText(/5 for Hypocenter, 11 for Raw-log baseline \(B1\)/)).toBeTruthy()
  })

  it('show one row per run and system, with all its reasons together', async () => {
    setup()
    await loaded()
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
    await loaded()
    const list = screen.getByRole('list', { name: 'Failed runs' })
    const items = within(list).getAllByRole('listitem').filter((li) => li.parentElement === list)
    const systems = items.map((li) => (li.textContent?.includes('Hypocenter') ? 'ours' : 'baseline'))
    expect(systems).toEqual([...Array(5).fill('ours'), ...Array(11).fill('baseline')])
  })

  it('are never collapsed', async () => {
    setup()
    await loaded()
    const section = screen.getByRole('region', { name: /Failures/ })
    expect(section.querySelector('details, [aria-expanded]')).toBeNull()
    expect(within(section).queryByRole('button')).toBeNull()
  })

  it('wrap long strings anywhere', async () => {
    const longer = realReport()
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
    await loaded()
    const details = heading('Report details')
    for (const name of ['Every number', /^Failures/, /^Runs/]) {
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

it('keeps Code Fix outcomes outside the diagnosis score', async () => {
  setup()
  const score = await loaded()
  const section = screen.getByRole('region', {name:'Code Fix evaluation'})
  expect(within(section).queryByRole('cell', { name: 'not run' })).toBeNull()
  expect(within(section).getAllByRole('cell', { name: 'no' })).toHaveLength(1)
  expect(within(score).queryByText('Pending')).toBeNull()
  expect(section.textContent).not.toMatch(/%/)
})
