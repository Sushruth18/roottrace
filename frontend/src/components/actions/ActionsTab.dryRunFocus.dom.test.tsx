// Request dry-run goes away once the result is in, and a keyboard user who pressed it would be left on
// <body>. Focus moves on to the next step, Approve, instead. Focus that is somewhere else stays there.
// The API module is mocked, so these tests send no request anywhere.
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { dryRunAction, listActions } from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId } from '@/mocks/s7'
import { makeAction } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
  dryRunAction: vi.fn(),
}))

const proposed = makeAction({ status: 'proposed', dry_run_diff: null, action_hash: null })
const done = makeAction({ status: 'dry_run_done' })
let server: ActionRecord[]

beforeEach(() => {
  server = [proposed]
  vi.mocked(listActions).mockReset()
  vi.mocked(listActions).mockImplementation(async () => server)
  vi.mocked(dryRunAction).mockReset()
  // Queued: the answer is still the proposed action; the result comes later, with an event.
  vi.mocked(dryRunAction).mockImplementation(async () => proposed)
})

function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <button type="button">Elsewhere</button>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  return { client, user: userEvent.setup() }
}

async function resultArrives(client: QueryClient) {
  server = [done]
  await act(async () => {
    await client.invalidateQueries({ queryKey: queryKeys.actions(s7IncidentId) })
  })
  await screen.findByRole('button', { name: /^Approve/ })
}

describe('when the dry-run result arrives', () => {
  it('moves focus from the vanished Request dry-run button to Approve', async () => {
    const { client, user } = setup()
    const request = await screen.findByRole('button', { name: 'Request dry-run' })
    request.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(dryRunAction).toHaveBeenCalled())

    await resultArrives(client)
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: /^Approve/ })))
  })

  it('leaves focus alone when it is somewhere else on the page', async () => {
    const { client, user } = setup()
    await user.click(await screen.findByRole('button', { name: 'Request dry-run' }))
    const elsewhere = screen.getByRole('button', { name: 'Elsewhere' })
    elsewhere.focus()

    await resultArrives(client)
    expect(document.activeElement).toBe(elsewhere)
  })
})
