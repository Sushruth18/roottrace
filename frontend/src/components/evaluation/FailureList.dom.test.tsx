// The failure list for a report with more than one attempt per run (k > 1).
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import real from '../../../../eval/reports/2026-12-10/results.json'
import { FailureList } from '@/components/evaluation/FailureList'
import { validateEvalResults } from '@/lib/evalValidation'
import type { EvalFailure } from '@/types/api'

const base = (): EvalFailure => {
  const checked = validateEvalResults(structuredClone(real))
  if (!checked.ok) throw new Error(checked.error)
  return checked.data.failures[0]
}

afterEach(() => vi.restoreAllMocks())

describe('FailureList with k > 1', () => {
  const failures: EvalFailure[] = [1, 2].map((repetition) => ({ ...base(), run_id: 'r-1', system: 'RT', repetition }))

  it('shows each attempt as its own row, labelled, without a key clash', () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
    render(<FailureList failures={failures} attempts={2} />)
    const rows = [...screen.getByRole('list', { name: 'Failed runs' }).children] as HTMLElement[]
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('attempt 1 of 2')
    expect(rows[1].textContent).toContain('attempt 2 of 2')
    expect(screen.getByRole('heading', { name: 'Failures: 1 run failed, in 2 attempts' })).toBeTruthy()
    expect(errors.mock.calls.some(([m]) => String(m).includes('same key'))).toBe(false)
  })

  it('does not mention attempts for a report with one attempt per run', () => {
    render(<FailureList failures={[failures[0]]} attempts={1} />)
    expect(screen.queryByText(/attempt/)).toBeNull()
  })
})
