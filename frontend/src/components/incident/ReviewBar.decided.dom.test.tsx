// After a review this person saved, the card says what they just decided. "Already reviewed" is kept for a
// hypothesis someone else reviewed first (the server answered 409, or it was reviewed before the page
// loaded). The API module is mocked, so these tests send no request anywhere.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ReviewBar } from '@/components/incident/ReviewBar'
import { ApiError, reviewHypothesis } from '@/lib/api'
import { s7Investigation } from '@/mocks/s7'
import type { HypothesisView } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  reviewHypothesis: vi.fn(),
}))

const open = s7Investigation.hypotheses.find((h) => h.rank === 1)! as HypothesisView
const locked = (status: string): HypothesisView => ({ ...open, status, allowed_verdicts: [] }) as HypothesisView

beforeEach(() => {
  vi.mocked(reviewHypothesis).mockReset()
})

function setup(hypothesis: HypothesisView) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  const ui = (h: HypothesisView) => (
    <QueryClientProvider client={client}>
      <ReviewBar incidentId="INC-0001" hypothesis={h} />
    </QueryClientProvider>
  )
  const view = render(ui(hypothesis))
  // The refetch after the review brings the hypothesis back with no verdicts left.
  return { user: userEvent.setup(), refetched: (h: HypothesisView) => view.rerender(ui(h)) }
}

describe('the review block after a review', () => {
  it('says the hypothesis was just confirmed, not that it was already reviewed', async () => {
    vi.mocked(reviewHypothesis).mockResolvedValue({ hypothesis: locked('human_confirmed') })
    const { user, refetched } = setup(open)
    await user.click(screen.getByRole('button', { name: 'Confirm hypothesis 1' }))
    await vi.waitFor(() => expect(reviewHypothesis).toHaveBeenCalled())
    refetched(locked('human_confirmed'))

    expect(await screen.findByText('You confirmed hypothesis 1.')).toBeTruthy()
    expect(screen.queryByText(/already reviewed/i)).toBeNull()
  })

  it('says the hypothesis was just rejected', async () => {
    vi.mocked(reviewHypothesis).mockResolvedValue({ hypothesis: locked('human_rejected') })
    const { user, refetched } = setup(open)
    await user.click(screen.getByRole('button', { name: 'Reject' }))
    await user.type(screen.getByLabelText('Note (required)'), 'Catalog was quiet.')
    await user.click(screen.getByRole('button', { name: 'Reject hypothesis 1' }))
    await vi.waitFor(() => expect(reviewHypothesis).toHaveBeenCalled())
    refetched(locked('human_rejected'))

    expect(await screen.findByText('You rejected hypothesis 1. The server will not dry-run or approve an action proposed for it.')).toBeTruthy()
  })

  it('keeps "already reviewed" when someone else got there first (409)', async () => {
    vi.mocked(reviewHypothesis).mockImplementation(async () => {
      throw new ApiError(409, 'hypothesis was already reviewed', 'conflict')
    })
    const { user, refetched } = setup(open)
    await user.click(screen.getByRole('button', { name: 'Confirm hypothesis 1' }))
    await vi.waitFor(() => expect(reviewHypothesis).toHaveBeenCalled())
    refetched(locked('human_rejected'))

    expect(await screen.findByText(/already reviewed/i)).toBeTruthy()
    expect(screen.queryByText(/^You /)).toBeNull()
  })

  it('keeps "already reviewed" for a hypothesis reviewed before the page loaded', () => {
    setup(locked('human_confirmed'))
    expect(screen.getByText(/already reviewed/i)).toBeTruthy()
  })
})
