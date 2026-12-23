// Starting an approved action when the answer is lost or the approval has run out, and what verification
// shows when the backend stops reporting. The API module is mocked, so these tests send no request anywhere.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { ApiError, approveAction, executeAction, listActions } from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId } from '@/mocks/s7'
import { APPROVAL, EXECUTED, makeAction, verification } from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
  approveAction: vi.fn(),
  executeAction: vi.fn(),
}))

/** An approval that has not run out on any clock these tests run on. */
const LIVE_APPROVAL = { ...APPROVAL, expires_at: '2099-01-01T00:00:00Z' }
const approved = makeAction({ status: 'approved', latest_approval: LIVE_APPROVAL })
const executing = makeAction({ status: 'executing', latest_approval: LIVE_APPROVAL })
const LOST = () => new TypeError('Failed to fetch')

/** What the mocked backend holds. listActions answers from it, or waits on a held reply. */
let server: ActionRecord[]
let held: { release: () => void; fail: (err: Error) => void }[]
let holdNext: boolean
let failNext: Error | null

function deferList() {
  vi.mocked(listActions).mockImplementation(() => {
    if (failNext) {
      const err = failNext
      failNext = null
      return Promise.reject(err)
    }
    if (!holdNext) return Promise.resolve(server)
    return new Promise<ActionRecord[]>((resolve, reject) => {
      const snapshot = server
      held.push({ release: () => resolve(snapshot), fail: reject })
    })
  })
}

function setup(initial: ActionRecord[]) {
  server = initial
  held = []
  holdNext = false
  failNext = null
  deferList()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  const user = userEvent.setup()
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  return { client, user }
}

const executeButton = () => screen.queryByRole('button', { name: 'Execute approved action' })

beforeEach(() => {
  vi.mocked(approveAction).mockReset()
  vi.mocked(executeAction).mockReset()
})
afterEach(() => {
  vi.useRealTimers()
})

describe('a start that got no answer', () => {
  it('hides Execute and says so until a check that began after the error comes back', async () => {
    const { user } = setup([approved])
    vi.mocked(executeAction).mockImplementation(async () => {
      server = [executing] // the server took it; the answer never arrived
      throw LOST()
    })
    holdNext = true
    await user.click(await screen.findByRole('button', { name: 'Execute approved action' }))

    expect(await screen.findByText("We don't know if it started. Checking…")).toBeTruthy()
    expect(executeButton()).toBeNull()
    expect(screen.queryByText(/you can start it again/i)).toBeNull()

    // Release every reply the page is waiting on: only the check's reply says anything new.
    holdNext = false
    await act(async () => held.forEach((h) => h.release()))
    await waitFor(() =>
      expect(within(screen.getByRole('region', { name: 'Execution progress' })).getByRole('status').textContent).toMatch(
        /executing/i,
      ),
    )
    expect(executeButton()).toBeNull()
    expect(screen.queryByText("We don't know if it started. Checking…")).toBeNull()
    expect(executeAction).toHaveBeenCalledTimes(1)
  })

  it('does not let a reply to a read that began before the error bring Execute back', async () => {
    const { client, user } = setup([approved])
    await screen.findByRole('button', { name: 'Execute approved action' })
    // A refresh already on its way (an event, a poll) when Execute is pressed: it will say "approved".
    holdNext = true
    void client.invalidateQueries({ queryKey: queryKeys.actions(s7IncidentId) })
    await waitFor(() => expect(held).toHaveLength(1))
    const early = held[0]

    vi.mocked(executeAction).mockImplementation(async () => {
      server = [executing]
      throw LOST()
    })
    await user.click(screen.getByRole('button', { name: 'Execute approved action' }))
    expect(await screen.findByText("We don't know if it started. Checking…")).toBeTruthy()

    await act(async () => early.release())
    expect(executeButton()).toBeNull()
    expect(screen.getByText("We don't know if it started. Checking…")).toBeTruthy()

    holdNext = false
    await act(async () => held.slice(1).forEach((h) => h.release()))
    await waitFor(() => expect(screen.queryByText("We don't know if it started. Checking…")).toBeNull())
    expect(executeButton()).toBeNull()
  })

  it('keeps checking when the check fails, offers Check again, and never Execute', async () => {
    const { user } = setup([approved])
    vi.mocked(executeAction).mockRejectedValue(LOST()) // the server did not take it
    await screen.findByRole('button', { name: 'Execute approved action' })
    // The refresh after the write and the check both fail.
    vi.mocked(listActions).mockRejectedValue(LOST())
    await user.click(screen.getByRole('button', { name: 'Execute approved action' }))

    const again = await screen.findByRole('button', { name: 'Check again' })
    expect(screen.getByText(/we don't know if it started/i)).toBeTruthy()
    expect(executeButton()).toBeNull()

    deferList()
    await user.click(again)
    // The check shows it is still approved: now, and only now, it can be started again.
    expect(await screen.findByRole('button', { name: 'Execute approved action' })).toBeTruthy()
    expect(screen.getByText(/the check shows it did not start/i)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull()
    expect(executeAction).toHaveBeenCalledTimes(1)
  })

  it('checks again on its own after a failed check', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { user } = setup([approved])
    vi.mocked(executeAction).mockRejectedValue(LOST())
    await screen.findByRole('button', { name: 'Execute approved action' })
    vi.mocked(listActions).mockRejectedValue(LOST())
    await user.click(screen.getByRole('button', { name: 'Execute approved action' }))
    await screen.findByRole('button', { name: 'Check again' })
    const calls = vi.mocked(listActions).mock.calls.length

    deferList()
    server = [executing]
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(vi.mocked(listActions).mock.calls.length).toBeGreaterThan(calls)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull())
    expect(executeButton()).toBeNull()
  })

  it('works the same on the one-click approve path', async () => {
    const { user } = setup([makeAction()])
    vi.mocked(approveAction).mockImplementation(async () => {
      server = [approved]
      return approved
    })
    vi.mocked(executeAction).mockImplementation(async () => {
      server = [executing]
      throw LOST()
    })
    holdNext = true
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/target name/i), 'payment')
    await user.type(within(dialog).getByLabelText(/reason/i), 'Confirmed.')
    await user.click(within(dialog).getByRole('button', { name: 'Approve rollback' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    // Every read is still on its way, so the card may still read "dry-run done": neither Approve nor
    // Execute is offered until the check answers.
    expect(await screen.findByText("We don't know if it started. Checking…")).toBeTruthy()
    expect(executeButton()).toBeNull()
    expect(screen.queryByRole('button', { name: 'Approve rollback' })).toBeNull()

    holdNext = false
    await act(async () => held.forEach((h) => h.release()))
    await waitFor(() => expect(screen.queryByText("We don't know if it started. Checking…")).toBeNull())
    expect(executeButton()).toBeNull()
  })
})

describe('an approval that has run out', () => {
  const reRun = /cancel this action, then choose re-run investigation/i

  it('hides Execute once expires_at has passed, says when, and keeps Cancel', async () => {
    setup([makeAction({ status: 'approved', latest_approval: { ...APPROVAL, expires_at: '2026-12-13T13:49:43Z' } })])
    expect(await screen.findByText(/the approval expired at 13 Dec 2026, 19:19:43 IST/i)).toBeTruthy()
    expect(executeButton()).toBeNull()
    expect(screen.getByRole('button', { name: 'Cancel action' })).toBeTruthy()
    expect(screen.getByText(reRun)).toBeTruthy()
    expect(screen.queryByText(/approval token expires at/i)).toBeNull()
    const status = within(screen.getByRole('region', { name: 'Execution progress' })).getByRole('status')
    expect(status.textContent).not.toMatch(/waiting for execution to start/i)
    expect(status.textContent).toMatch(/approval has expired/i)
  })

  it.each([
    ['approval_token_expired', 'stored approval token has expired', /the server reports this approval as expired/i],
    ['approval_token_invalid', 'token signature mismatch', /the server no longer accepts this approval/i],
  ])('believes the server (%s) even while the clock says there is time left', async (code, message, says) => {
    const { user } = setup([approved])
    vi.mocked(executeAction).mockRejectedValue(new ApiError(409, message, code))
    await user.click(await screen.findByRole('button', { name: 'Execute approved action' }))

    expect(await screen.findByText(says)).toBeTruthy()
    // The stored expiry is still ahead: printing it would contradict the server (D5).
    expect(screen.queryByText(/2099-01-01/)).toBeNull()
    expect(screen.getByText(reRun)).toBeTruthy()
    expect(executeButton()).toBeNull()
    expect(screen.getByRole('button', { name: 'Cancel action' })).toBeTruthy()
    expect(screen.queryByText(/you can start it again/i)).toBeNull()
    await new Promise((r) => setTimeout(r, 300))
    expect(executeAction).toHaveBeenCalledTimes(1)
  })

  it('works the same on the one-click approve path', async () => {
    const { user } = setup([makeAction()])
    vi.mocked(approveAction).mockImplementation(async () => {
      server = [approved]
      return approved
    })
    vi.mocked(executeAction).mockRejectedValue(
      new ApiError(409, 'stored approval token has expired', 'approval_token_expired'),
    )
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/target name/i), 'payment')
    await user.type(within(dialog).getByLabelText(/reason/i), 'Confirmed.')
    await user.click(within(dialog).getByRole('button', { name: 'Approve rollback' }))

    expect(await screen.findByText(/the server reports this approval as expired/i)).toBeTruthy()
    expect(executeButton()).toBeNull()
    expect(screen.getByRole('button', { name: 'Cancel action' })).toBeTruthy()
  })
})

describe('verification that stops reporting', () => {
  const sample = (at: string) => ({ at, service: 'payment', err_ratio: 0, p95_s: 0.08, alerts: [] })

  it('counts "healthy for" from the backend samples only, so it does not grow on the browser clock', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date('2026-12-13T13:49:11Z'))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
    client.setQueryData(queryKeys.actions(s7IncidentId), [
      makeAction({
        status: 'executed',
        ...EXECUTED,
        latest_approval: LIVE_APPROVAL,
        verification: verification({ healthy_since: '2026-12-13T13:49:00Z', samples: [sample('2026-12-13T13:49:10Z')] }),
      }),
    ])
    render(
      <QueryClientProvider client={client}>
        <ActionsTab incidentId={s7IncidentId} />
      </QueryClientProvider>,
    )
    expect(screen.getByText('Healthy for 10 of 30 s')).toBeTruthy()
    act(() => {
      vi.advanceTimersByTime(120_000)
    })
    expect(screen.getByText('Healthy for 10 of 30 s')).toBeTruthy()
  })

  it('says nothing has reported once 60 s pass after execution with no verification record', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date(Date.parse(EXECUTED.executed_at) + 55_000))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
    client.setQueryData(queryKeys.actions(s7IncidentId), [
      makeAction({ status: 'executed', ...EXECUTED, latest_approval: LIVE_APPROVAL, verification: null }),
    ])
    render(
      <QueryClientProvider client={client}>
        <ActionsTab incidentId={s7IncidentId} />
      </QueryClientProvider>,
    )
    expect(screen.getByText('Verification is starting.')).toBeTruthy()
    act(() => {
      vi.advanceTimersByTime(6000)
    })
    expect(screen.getByText(/nothing has reported on verification since 13 Dec 2026, 19:18:39 IST/i)).toBeTruthy()
    expect(screen.queryByText('Verification is starting.')).toBeNull()
    const progress = screen.getByRole('region', { name: 'Execution progress' })
    expect(within(progress).getByRole('status').textContent).toMatch(/verifying/i)
    expect(document.querySelector('[class*="healthy"]')).toBeNull()
  })
})
