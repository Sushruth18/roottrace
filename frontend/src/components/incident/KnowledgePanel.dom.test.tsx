import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import * as knowledge from '@/lib/knowledge'
import { sampleCode, sampleFix } from '@/mocks/codefix'
import { KnowledgePanel } from './KnowledgePanel'

afterEach(() => vi.restoreAllMocks())

it('loads only when asked, then draws the graph and links the earlier incident', async () => {
  const find = vi.spyOn(knowledge, 'findPastCases').mockResolvedValue({
    cases: [{ incidentId: 'INC-0042', match: 'same', fix: { ...sampleFix, status: 'proven' } }],
    checked: 5,
    unreadable: 0,
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <KnowledgePanel incidentId="INC-0043" investigationId="x" code={sampleCode} fix={null} />
    </QueryClientProvider>,
  )
  expect(find).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Show knowledge graph' }))
  await screen.findByText(/Seen before: 1 same/)
  expect(screen.getByRole('img', { name: /Knowledge graph of INC-0043/ })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'INC-0042' }).getAttribute('href')).toBe(
    '/incidents/INC-0042?tab=code-fix',
  )
})
