import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { CodeFixEvaluation, type CodeFixReport } from './CodeFixEvaluation'
import canonical from '../../../../codefix_eval/results.json'
import outcome from '../../../../codefix_eval/review_outcome.json'
import report from '@/lib/codeFixResults.json'

afterEach(cleanup)

const footer = () => screen.getByRole('row', { name: /^Yes \/ applicable/ })
const counts = () =>
  within(footer())
    .getAllByRole('cell')
    .map((cell) => cell.textContent)

it('is an exact copy of the evaluation results', () => {
  expect(report).toEqual(canonical)
})

it('shows every bug and the counts of this run', () => {
  render(<CodeFixEvaluation />)
  for (const bug of canonical.bugs) expect(screen.getByText(bug.title)).toBeTruthy()
  expect(counts()).toEqual(['6 of 6', '6 of 6', '5 of 5', '5 of 5', '4 of 5', '5 of 5', '5 of 5'])
  expect(screen.getAllByRole('cell', { name: 'no' })).toHaveLength(1)
  expect(screen.getAllByRole('cell', { name: 'n/a' })).toHaveLength(5)
  expect(screen.queryByRole('cell', { name: 'not run' })).toBeNull()
})

it('says above the table what the numbers are worth', () => {
  render(<CodeFixEvaluation />)
  const caveat = screen.getByText('Six small bugs we wrote ourselves. Not a general success rate.')
  const table = screen.getAllByRole('table')[0]
  expect(caveat.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('shows the failed fix of b5 with its reason', () => {
  render(<CodeFixEvaluation />)
  const failures = within(screen.getByRole('list', { name: 'Failed Code Fix checks' })).getAllByRole('listitem')
  expect(failures).toHaveLength(1)
  expect(failures[0].textContent).toContain('b5: New test passed after')
  expect(failures[0].textContent).toContain('it fails with the fix: 1 failed')
  expect(failures[0].textContent).toContain('the route catches it and answers 500')
})

it('shows what a person must decide for b2, b3 and b4, in the words of the review', () => {
  render(<CodeFixEvaluation />)
  const notes = within(screen.getByRole('list', { name: 'Values a person must decide' })).getAllByRole('listitem')
  expect(notes.map((note) => note.textContent?.slice(0, 2))).toEqual(['b2', 'b3', 'b4'])
  for (const [index, id] of (['b2', 'b3', 'b4'] as const).entries()) {
    const shown = notes[index].textContent!.slice('b2: '.length)
    expect(outcome.notes[id]).toBe(`Right. ${shown}`)
  }
  expect(screen.getByText(/written by an AI/)).toBeTruthy()
})

it('shows "not run" as no result, never as a pass or a failure', () => {
  const why = 'no image roottrace-shop-tests:local'
  const waiting: CodeFixReport = {
    ...report,
    runner: why,
    bugs: (report as CodeFixReport).bugs.map((bug) =>
      bug.id === 'b6'
        ? bug
        : {
            ...bug,
            cells: {
              ...bug.cells,
              ...Object.fromEntries(
                ['before', 'after', 'old_tests', 'kept'].map((key) => [key, { value: 'not run', reason: why }]),
              ),
            },
          },
    ),
  }
  render(<CodeFixEvaluation report={waiting} />)
  const cells = screen.getAllByRole('cell', { name: 'not run' })
  expect(cells).toHaveLength(20)
  for (const cell of cells) expect(cell.className).not.toContain('critical')
  expect(counts()).toEqual(['6 of 6', '6 of 6', '5 of 5', '0 of 5', '0 of 5', '0 of 5', '0 of 5'])
  expect(screen.getByText(/The execution runner was unavailable/).textContent).toContain('b1, b2, b3, b4, b5')
  // Nothing was tested, so nothing failed and no note may say that the tests pass.
  expect(screen.queryByRole('list', { name: 'Failed Code Fix checks' })).toBeNull()
  expect(screen.queryByRole('list', { name: 'Values a person must decide' })).toBeNull()
})
