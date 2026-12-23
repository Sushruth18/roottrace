// The server can refuse a start as approval_token_expired while the stored expires_at is still ahead
// (another clock, a token the server dropped). The card then says only that the server reports the approval
// as expired, and prints no time that contradicts it, whatever the server's reason.
// The API module is mocked, so these tests send no request anywhere.
import { render, screen, within } from '@testing-library/react'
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

beforeEach(() => {
  vi.mocked(listActions).mockReset()
  vi.mocked(executeAction).mockReset()
})

async function refusedAsExpired(expiresAt: string, code = 'approval_token_expired', message = 'stored approval token has expired') {
  const approved = makeAction({ status: 'approved', latest_approval: { ...APPROVAL, expires_at: expiresAt } })
  vi.mocked(listActions).mockResolvedValue([approved])
  vi.mocked(executeAction).mockRejectedValue(
    new ApiError(409, message, code),
  )
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } })}
    >
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  await userEvent.setup().click(await screen.findByRole('button', { name: 'Execute approved action' }))
  return screen.findByRole('region', { name: 'Approval expired' })
}

describe('an approval the server reports as expired', () => {
  it('says only that, with no time, while the stored expiry is still ahead', async () => {
    const box = await refusedAsExpired('2099-01-01T00:00:00Z')
    const text = box.textContent ?? ''
    expect(within(box).getByText('The server reports this approval as expired.')).toBeTruthy()
    expect(text).not.toMatch(/2099/)
    expect(text).not.toMatch(/valid until/i)
  })

  it('prints no future time either when the server refuses the token for another reason', async () => {
    const box = await refusedAsExpired('2099-01-01T00:00:00Z', 'approval_token_invalid', 'token signature mismatch')
    const text = box.textContent ?? ''
    expect(text).toMatch(/The server no longer accepts this approval \(token signature mismatch\)\./)
    expect(text).not.toMatch(/2099|valid until/i)
  })
})
