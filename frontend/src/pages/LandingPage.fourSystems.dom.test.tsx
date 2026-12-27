// The landing page with the report that is coming: four systems, ten recordings, two tries for RT and B1, one
// for A0 and B2. The report is made up (src/test/evalFixtures.ts) and stands in for the bundled one.
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { landingResults } from '@/landing/results'
import { LandingPage } from '@/pages/LandingPage'
import { realReport, reportWithFourSystemsTwoTries, summaryOf } from '@/test/evalFixtures'

vi.mock('@/lib/evalStatic', async () => {
  const { reportWithFourSystemsTwoTries } = await import('@/test/evalFixtures')
  return { getStaticEvalResults: reportWithFourSystemsTwoTries }
})

const LOGS_ONLY = 'The same AI, given only the error logs and the alerts'

describe('the landing page with four systems and two tries', () => {
  it('shows B1 under "The same AI, …", not the first other system, and right answers out of all answers', () => {
    const report = reportWithFourSystemsTwoTries()
    expect(report.summary[1].system).toBe('A0') // the first system that is not ours
    render(
      <Providers>
        <MemoryRouter>
          <LandingPage />
        </MemoryRouter>
      </Providers>,
    )
    const results = document.getElementById('results')!
    expect(within(results).getByText(LOGS_ONLY).parentElement!.textContent).toBe(`${LOGS_ONLY} 2 of 20`)
    expect(within(results).getByText('Hypocenter').parentElement!.textContent).toBe('Hypocenter 11 of 20')
    for (const total of within(results).getAllByText('of 20')) expect(total.className).not.toContain('sr-only')
    expect(parseFloat(results.querySelector<HTMLElement>(`[data-bar="${LOGS_ONLY}"]`)!.style.width)).toBeCloseTo(10, 3)
  })

  it('counts ten recorded failures, each tried twice, and never twenty', () => {
    render(
      <Providers>
        <MemoryRouter>
          <LandingPage />
        </MemoryRouter>
      </Providers>,
    )
    const said = screen.getByRole('main').textContent!
    expect(said).toContain('the cause of 10 recorded failures, 2 times each. Here’s how many of all those answers were right.')
    expect(said).toContain('with 2 tries at each failure.')
    expect(said).not.toMatch(/20 recorded|first answer/)
  })
})

describe('landingResults', () => {
  it('fails loudly without B1, whatever other systems are there', () => {
    const report = reportWithFourSystemsTwoTries()
    report.summary = report.summary.filter((s) => s.system !== 'B1')
    expect(() => landingResults(report)).toThrow(/no B1/)
  })

  it('says "up to" when the two did not get the same number of tries', () => {
    const report = reportWithFourSystemsTwoTries()
    report.runs = report.runs.filter((r) => r.system !== 'B1' || r.repetition === 1)
    report.answers_per_run = { ...report.answers_per_run, B1: 1 }
    expect(landingResults(report)).toMatchObject({ recordings: 10, tries: 2, sameTries: false })
  })

  it('reads one try as before', () => {
    const report = realReport()
    expect(landingResults(report)).toEqual({
      ours: { label: 'Hypocenter', ...summaryOf(report, 'RT').top1.all },
      baseline: { label: 'Raw-log baseline (B1)', ...summaryOf(report, 'B1').top1.all },
      recordings: 11,
      tries: 1,
      sameTries: true,
      measuredOn: '10 Dec 2026',
    })
  })
})
