import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { KnowledgeRules } from './KnowledgeRules'

afterEach(cleanup)

it('states the rules as text, with nothing to press', () => {
  render(<KnowledgeRules />)
  expect(screen.getByRole('heading', { level: 2, name: 'Knowledge base rules' })).toBeTruthy()
  expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
    'What qualifies',
    'What an entry records',
    'How it may be used',
  ])
  expect(screen.getByText(/every incident goes through the normal diagnosis pipeline/)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})
