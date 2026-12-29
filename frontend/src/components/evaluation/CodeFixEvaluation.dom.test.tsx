import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { CodeFixEvaluation } from './CodeFixEvaluation'

it('shows pending sample rows only in mock mode', () => {
  const view = render(<CodeFixEvaluation sample />)
  expect(screen.getAllByText('Pending')).toHaveLength(6)
  expect(screen.getByText(/Sample layout/)).toBeTruthy()
  view.rerender(<CodeFixEvaluation sample={false} />)
  expect(screen.getByText(/results are unavailable/)).toBeTruthy()
  expect(screen.queryByText('Pending')).toBeNull()
})
