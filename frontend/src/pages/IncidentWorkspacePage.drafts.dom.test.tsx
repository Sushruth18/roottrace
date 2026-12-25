// What a person typed survives a switch of tabs and Escape, until it has been sent. The typed target name never
// does: it is the check that they mean this action. The API module is mocked: no request is sent anywhere.
import { configure, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TooltipProvider } from '@/components/ui/tooltip'
import { ApiError, approveAction, decideAction, executeAction, listActions, reviewHypothesis } from '@/lib/api'
import { s7IncidentId, s7Investigation } from '@/mocks/s7'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import { makeAction } from '@/test/actionFixtures'
import type { HypothesisView } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  approveAction: vi.fn(),
  decideAction: vi.fn(),
  executeAction: vi.fn(),
  listActions: vi.fn(),
  reviewHypothesis: vi.fn(),
}))
configure({ asyncUtilTimeout: 8000 })

beforeEach(() => {
  for (const call of [approveAction, decideAction, executeAction, reviewHypothesis]) vi.mocked(call).mockReset()
  vi.mocked(listActions).mockResolvedValue([makeAction()])
})

function setup(tab: 'diagnosis' | 'actions') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  const router = createMemoryRouter([{ path: '/incidents/:id', element: <IncidentWorkspacePage /> }], {
    initialEntries: [`/incidents/${s7IncidentId}?tab=${tab}`],
  })
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  const user = userEvent.setup()
  const open = async (name: string) => {
    await user.click(screen.getByRole('tab', { name }))
    await screen.findByRole('tabpanel', { name })
  }
  return { user, awayAndBack: async (name: string) => (await open('Timeline'), await open(name)) }
}
const value = (el: HTMLElement) => (el as HTMLInputElement | HTMLTextAreaElement).value
const answer = async () => within(await screen.findByRole('article', { name: 'Hypothesis 1' }))
const reviewed = { hypothesis: { ...s7Investigation.hypotheses[0], status: 'human_confirmed' } as HypothesisView }

describe('a review note', () => {
  it('is still there after a look at another tab, and gone once the review is saved', async () => {
    vi.mocked(reviewHypothesis).mockResolvedValue(reviewed)
    const { user, awayAndBack } = setup('diagnosis')
    await user.type((await answer()).getByLabelText('Note (optional)'), 'Matches the deploy.')
    await awayAndBack('Diagnosis')
    expect(value((await answer()).getByLabelText('Note (optional)'))).toBe('Matches the deploy.')

    await user.click((await answer()).getByRole('button', { name: 'Confirm hypothesis 1' }))
    await waitFor(() => expect(reviewHypothesis).toHaveBeenCalledTimes(1))
    await awayAndBack('Diagnosis')
    expect(value((await answer()).getByLabelText('Note (optional)'))).toBe('')
  }, 30_000)

  it('is kept when the server refuses the review', async () => {
    vi.mocked(reviewHypothesis).mockImplementation(async () => {
      throw new ApiError(500, 'boom')
    })
    const { user, awayAndBack } = setup('diagnosis')
    await user.type((await answer()).getByLabelText('Note (optional)'), 'Keep me.')
    await user.click((await answer()).getByRole('button', { name: 'Confirm hypothesis 1' }))
    await waitFor(() => expect(reviewHypothesis).toHaveBeenCalledTimes(1))
    await awayAndBack('Diagnosis')
    expect(value((await answer()).getByLabelText('Note (optional)'))).toBe('Keep me.')
  }, 30_000)
})

describe('a reason to block or cancel', () => {
  it('is kept per decision across tabs, and cleared once it was sent', async () => {
    vi.mocked(decideAction).mockResolvedValue(makeAction())
    const { user, awayAndBack } = setup('actions')
    await user.click(await screen.findByRole('button', { name: 'Block action' }))
    await user.type(screen.getByLabelText(/reason to block/i), 'Wrong service.')
    await awayAndBack('Actions')
    await user.click(await screen.findByRole('button', { name: 'Cancel action' }))
    expect(value(screen.getByLabelText(/reason to cancel/i))).toBe('')
    await user.click(screen.getByRole('button', { name: 'Block action' }))
    expect(value(screen.getByLabelText(/reason to block/i))).toBe('Wrong service.')

    await user.click(screen.getByRole('button', { name: 'Confirm block' }))
    await waitFor(() => expect(screen.queryByLabelText(/reason to block/i)).toBeNull())
    await user.click(screen.getByRole('button', { name: 'Block action' }))
    expect(value(screen.getByLabelText(/reason to block/i))).toBe('')
  }, 30_000)
})

describe('the approval dialog', () => {
  const openDialog = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = within(await screen.findByRole('dialog'))
    return { target: dialog.getByLabelText(/target name/i), reason: dialog.getByLabelText(/reason/i), dialog }
  }

  it('keeps the reason after Escape and a switch of tabs, and the target name starts empty every time', async () => {
    const { user, awayAndBack } = setup('actions')
    const first = await openDialog(user)
    await user.type(first.target, 'payment')
    await user.type(first.reason, 'Rounding regression.')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    const second = await openDialog(user)
    expect(value(second.target)).toBe('')
    expect(value(second.reason)).toBe('Rounding regression.')
    expect((second.dialog.getByRole('button', { name: 'Approve rollback' }) as HTMLButtonElement).disabled).toBe(true)
    await user.type(second.target, 'pay')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    await awayAndBack('Actions')
    const third = await openDialog(user)
    expect(value(third.target)).toBe('')
    expect(value(third.reason)).toBe('Rounding regression.')
  }, 30_000)

  it('forgets the reason once the approval was accepted', async () => {
    vi.mocked(approveAction).mockResolvedValue(makeAction())
    vi.mocked(executeAction).mockResolvedValue(makeAction())
    const { user } = setup('actions')
    const { target, reason, dialog } = await openDialog(user)
    await user.type(target, 'payment')
    await user.type(reason, 'Go.')
    await user.click(dialog.getByRole('button', { name: 'Approve rollback' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(value((await openDialog(user)).reason)).toBe('')
  }, 30_000)
})
