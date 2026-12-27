// The Evaluation page with the report that is coming: four systems, ten recordings, two tries for RT and B1, one
// for A0 and B2, and a B2 that names a service and never a cause. The report is made up (src/test/evalFixtures.ts).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { validateEvalResults } from '@/lib/evalValidation'
import { EvaluationPage } from '@/pages/EvaluationPage'
import { reportWithFourSystemsTwoTries } from '@/test/evalFixtures'

vi.mock('@/lib/api', async (importOriginal) => {
  const { reportWithFourSystemsTwoTries } = await import('@/test/evalFixtures')
  return { ...(await importOriginal<typeof import('@/lib/api')>()), getEvalResults: vi.fn(async () => reportWithFourSystemsTwoTries()) }
})

beforeEach(async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <EvaluationPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  await screen.findByRole('region', { name: 'Score' })
})

const score = () => screen.getByRole('region', { name: 'Score' })
const cards = () => within(screen.getByRole('list', { name: 'Right answers' })).getAllByRole('listitem')

describe('the Evaluation page with four systems and two tries', () => {
  it('is a report the page accepts', () => {
    expect(validateEvalResults(reportWithFourSystemsTwoTries()).ok).toBe(true)
  })

  it('says ten recorded failures and how many tries, never twenty', () => {
    expect(score().textContent).toContain('the cause of 10 recorded failures, up to 2 times each. This is how many of all those answers put the right cause first.')
    expect(document.body.textContent).not.toMatch(/20 (recorded|recordings|runs)/)
  })

  it('names each system, with its right answers out of all its answers and its tries', () => {
    const said = cards().map((card) => card.textContent)
    expect(said).toHaveLength(4)
    expect(said[0]).toMatch(/^Hypocenter55%11 of 2010 recordings, 2 tries each$/)
    expect(said[1]).toMatch(/^Hypocenter without Gemini.*4 of 1010 recordings, one try each$/)
    expect(said[2]).toMatch(/^The same AI.*2 of 2010 recordings, 2 tries each$/)
    expect(said[3]).toMatch(/^Loudest service \(simple rule\)/)
  })

  it('has one square per answer, and none for a system the report does not judge on the cause', () => {
    const squares = cards().map((card) => [...card.querySelectorAll('[data-square]')].map((s) => s.getAttribute('data-square')))
    expect(squares.map((s) => s.length)).toEqual([20, 10, 20, 0])
    expect(squares[0].filter((s) => s === 'right')).toHaveLength(11)
    const b2 = cards()[3].textContent!
    expect(b2).toMatch(/Not judged on the cause: it names only a service\. It named the right service 4 of 10 times\./)
    expect(b2).not.toMatch(/0 of 0|0%|No runs with a known cause/)
  })

  it('weighs a failure, not an answer, in the note on the sample', () => {
    expect(score().textContent).toContain('all the answers to one failure are worth about 10 points')
    expect(score().textContent).not.toContain('about 5 points')
  })

  it('counts wrong answers, says out of how many, and tells two tries at one recording apart', () => {
    const misses = screen.getByRole('region', { name: 'The nine answers it got wrong' })
    expect(misses.textContent).toContain('Out of 20 answers: 10 recordings, 2 tries each.')
    const items = [...misses.querySelectorAll('.misses-groups li p:first-child')].map((p) => p.textContent)
    expect(items).toHaveLength(9)
    expect(new Set(items).size).toBe(9)
    expect(items.every((text) => /attempt [12] of 2$/.test(text!))).toBe(true)
  })

  it('says "not judged", not 0, in the table and the run list', async () => {
    await userEvent.click(screen.getByRole('button', { name: 'Show all measures' }))
    const table = within(screen.getByRole('table', { name: 'Results by system' }))
    const b2 = (label: string) => within(table.getByRole('rowheader', { name: label }).closest('tr')!).getAllByRole('cell')[3].textContent
    expect(b2('Right cause first')).toBe('Not judged')
    expect(b2('Top-1, all runs')).toBe('not judged')
    expect(b2('Right service, cause may differ')).toMatch(/^\d+ of 10$/)
    const rows = [...document.querySelectorAll('.run-table tr')]
    const outcomes = (name: string) =>
      rows
        .filter((r) => r.querySelector('[data-label="System"]')?.textContent === name)
        .map((r) => [...r.querySelectorAll('[data-label="Outcome"] [data-slot="badge"]')].map((b) => b.textContent))
    const loudest = outcomes('Loudest service (simple rule)')
    expect(loudest).toHaveLength(10)
    // Never "Miss": the cause is not judged, and the service still is.
    expect(loudest.filter((o) => o.join() === 'Not judged,Right service')).toHaveLength(4)
    expect(loudest.filter((o) => o.join() === 'Not judged,Wrong service')).toHaveLength(6)
    // The others are judged on the cause as before.
    expect(outcomes('Hypocenter')).toHaveLength(20)
    expect(outcomes('Hypocenter').flat()).not.toContain('Not judged')
  })

  it('counts runs and attempts apart, and gives the systems their names in the report’s own words too', () => {
    expect(screen.getByText('10 runs each, up to 2 attempts per run, on gemini-3.6-flash, 27 Dec 2026.')).toBeTruthy()
    expect(screen.getByText(/^Answers per run: Hypocenter 2, Hypocenter without Gemini 1, B1 2, Loudest service \(simple rule\) 1\./)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/\bA0\b|\bB2\b/)
  })
})
