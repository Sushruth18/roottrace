// The run table for a report with more than one attempt per run (k > 1).
import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import real from '../../../../eval/reports/2026-12-10/results.json'
import { RunTable } from '@/components/evaluation/RunTable'
import { validateEvalResults } from '@/lib/evalValidation'
import type { EvalRun } from '@/types/api'

const runs = (): EvalRun[] => {
  const checked = validateEvalResults(structuredClone(real))
  if (!checked.ok) throw new Error(checked.error)
  return checked.data.runs
}

describe('RunTable', () => {
  it('labels each attempt of a run and counts runs apart from attempts when k > 1', () => {
    const first = runs()[0]
    const twice = [1, 2].map((repetition) => ({ ...first, repetition }))
    render(<RunTable runs={twice} />)
    expect(screen.getByRole('heading', { name: 'Runs (1 run, 2 attempts)' })).toBeTruthy()
    const cells = screen.getAllByRole('row').slice(1).map((row) => within(row).getAllByRole('cell')[0].textContent)
    expect(cells).toEqual([`${first.run_id}attempt 1`, `${first.run_id}attempt 2`])
  })

  it('keeps the plain count and no attempt labels when each run ran once', () => {
    const all = runs()
    render(<RunTable runs={all} />)
    expect(screen.getByRole('heading', { name: `Runs (${all.length})` })).toBeTruthy()
    expect(screen.queryByText(/attempt/)).toBeNull()
  })
})
