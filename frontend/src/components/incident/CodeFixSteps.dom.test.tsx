import { render, screen, within } from '@testing-library/react'
import { it, expect } from 'vitest'
import { CodeFixSteps } from './CodeFixSteps'
import { demoIncident, sampleFix } from '@/mocks/codefix'
it('names every step in order and separates observed failure from failed testing', () => {
  render(
    <CodeFixSteps
      id="run"
      incident={{ ...demoIncident.incident, first_alert_at: '2026-12-28T12:30:00Z' }}
      fix={{ ...sampleFix, status: 'not_proven' }}
    />,
  )
  const rows = within(screen.getByRole('list', { name: 'Correction progress' })).getAllByRole('listitem')
  expect(rows).toHaveLength(7)
  ;['Released', 'Failed', 'Cause found', 'Fix drafted', 'Approved', 'Tested', 'Fix released'].forEach((name, i) =>
    expect(within(rows[i]).getByText(name)).toBeTruthy(),
  )
  expect(rows[1].textContent).toContain('18:00:00 IST')
  expect(rows[5].textContent).toContain('Unsuccessful')
  expect(screen.getByText(/Waiting for confirmation that the corrected code/)).toBeTruthy()
})
