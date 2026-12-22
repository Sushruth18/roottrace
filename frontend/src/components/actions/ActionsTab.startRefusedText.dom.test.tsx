// A start the server refused is shown with the server's own words, which are a lowercase clause with no
// full stop ("the executor is not taking jobs right now; nothing was started"). The sentence after it must
// still read as a new sentence. The API module is mocked, so these tests send no request anywhere.
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { ApiError, executeAction, listActions } from '@/lib/api'
import { s7IncidentId } from '@/mocks/s7'
import { APPROVAL, makeAction } from '@/test/actionFixtures'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
  executeAction: vi.fn(),
}))

const approved = makeAction({ status: 'approved', latest_approval: { ...APPROVAL, expires_at: '2099-01-01T00:00:00Z' } })

beforeEach(() => {
  vi.mocked(listActions).mockReset()
  vi.mocked(listActions).mockResolvedValue([approved])
  vi.mocked(executeAction).mockReset()
})

async function refusedWith(message: string) {
  vi.mocked(executeAction).mockRejectedValue(new ApiError(503, message, 'executor_unavailable'))
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Execute approved action' }))
  let text = ''
  await waitFor(() => {
    text = screen.getAllByRole('alert').map((el) => el.textContent ?? '').join(' ')
    expect(text).toMatch(/starting the execution failed/)
  })
  return text.replace(/\s+/g, ' ')
}

describe('a refused start', () => {
  it('ends the server\'s words with a full stop before the next sentence', async () => {
    const text = await refusedWith('the executor is not taking jobs right now; nothing was started')
    expect(text).toContain('nothing was started. Nothing retries on its own.')
  })

  it('does not add a second full stop when the server already ended its sentence', async () => {
    const text = await refusedWith('The executor is busy.')
    expect(text).toContain('The executor is busy. Nothing retries on its own.')
  })
})
