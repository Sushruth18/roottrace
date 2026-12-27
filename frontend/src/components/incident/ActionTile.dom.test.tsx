// The suggested fix on the Diagnosis tab: it does not ask for an approval the server says it will not take.
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'

import { ActionTile } from '@/components/incident/ActionTile'
import { listActions } from '@/lib/api'
import { s7IncidentId } from '@/mocks/s7'
import { APPROVAL, makeAction } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
}))

const ASKS = 'Nothing changes until a person approves it.'
const REASON = 'The cause was rejected, so this action can no longer run.'
const NO = { still_allowed: false, not_allowed_reason: REASON }

async function tile(action: Partial<ActionRecord>) {
  vi.mocked(listActions).mockResolvedValue([makeAction(action)])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  render(
    <QueryClientProvider client={client}>
      <ActionTile incidentId={s7IncidentId} onOpenActions={() => {}} />
    </QueryClientProvider>,
  )
  await screen.findByRole('listitem')
  return screen.getByRole('region', { name: /Suggested fix/ })
}

describe('an action the server does not allow any more', () => {
  it.each(['proposed', 'dry_run_done', 'approved'] as const)('%s: says why, and asks for no approval', async (status) => {
    const region = await tile({ status, latest_approval: status === 'approved' ? APPROVAL : null, ...NO })
    expect(screen.getByText(REASON)).toBeTruthy()
    expect(region.textContent).not.toContain(ASKS)
  })
})

describe('otherwise the tile is as it was', () => {
  it.each([
    ['allowed', { still_allowed: true, not_allowed_reason: null }],
    ['without the fields (an older backend)', {}],
  ])('%s: it says nothing changes until a person approves it', async (_name, fields) => {
    const region = await tile({ status: 'dry_run_done', ...fields })
    expect(region.textContent).toContain(ASKS)
  })

  it('an action that is over says so with its badge only', async () => {
    const region = await tile({ status: 'verified', still_allowed: false, not_allowed_reason: 'This action has already run.' })
    expect(region.textContent).not.toContain('This action has already run.')
  })
})
