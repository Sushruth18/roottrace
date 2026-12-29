import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { CodeFixEvaluation } from './CodeFixEvaluation'
import canonical from '../../../../codefix_eval/results.json'
import report from '@/lib/codeFixResults.json'
it('matches the approved fields for every bug', () => {
  expect(report).toEqual({
    at: canonical.at,
    mode: canonical.mode,
    runner: canonical.runner,
    bugs: canonical.bugs.map(({ id, title, service, cells, requests, rollback }) => ({
      id,
      title,
      service,
      cells,
      requests,
      rollback,
    })),
  })
  render(<CodeFixEvaluation />)
  for (const bug of canonical.bugs) expect(screen.getByText(bug.title)).toBeTruthy()
  expect(screen.getAllByText('not run')).toHaveLength(20)
})
