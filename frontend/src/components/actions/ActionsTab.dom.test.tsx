// The Actions tab: dry-run, the approval gate, block and cancel, progress and outcome (DESIGN.md, Approve gate).
// The API module is mocked, so these tests send no request anywhere.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import {
  ApiError,
  approveAction,
  decideAction,
  dryRunAction,
  executeAction,
  listActions,
} from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId } from '@/mocks/s7'
import {
  ACTION_HASH,
  ACTION_ID,
  APPROVAL,
  EXECUTED,
  LONG_PAST,
  makeAction,
  verification,
} from '@/test/actionFixtures'
import type { ActionRecord } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
  dryRunAction: vi.fn(),
  approveAction: vi.fn(),
  executeAction: vi.fn(),
  decideAction: vi.fn(),
}))

/** What the mocked backend currently holds; the mocked calls change it like the real one would. */
let server: ActionRecord[]

function setup(initial: ActionRecord[] = [makeAction()]) {
  server = initial
  vi.mocked(listActions).mockImplementation(async () => server)
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  const user = userEvent.setup()
  const view = render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  return { client, user, ...view }
}

/** Same, with the data already in the cache: the first render shows it, so fake timers can be on. */
function setupCached(action: ActionRecord) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  client.setQueryData(queryKeys.actions(s7IncidentId), [action])
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  return client
}

// expires_at far ahead: these tests are about other things than a token running out.
const approvedRecord = makeAction({ status: 'approved', latest_approval: { ...APPROVAL, expires_at: '2099-01-01T00:00:00Z' } })
const executingRecord = makeAction({ status: 'executing', latest_approval: APPROVAL })

async function openApproval(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
  return screen.findByRole('dialog')
}
const submitButton = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: 'Approve rollback' })
const targetField = (dialog: HTMLElement) => within(dialog).getByLabelText(/target name/i)
const reasonField = (dialog: HTMLElement) => within(dialog).getByLabelText(/reason/i)

beforeEach(() => {
  vi.mocked(approveAction).mockReset()
  vi.mocked(executeAction).mockReset()
  vi.mocked(decideAction).mockReset()
  vi.mocked(dryRunAction).mockReset()
})
afterEach(() => {
  vi.useRealTimers()
})

describe('action card', () => {
  it.each([
    ['proposed', 'Requires human approval'],
    ['dry_run_done', 'Requires human approval'],
    ['approved', 'Approved by a person'],
    ['executing', 'Approved by a person'],
    ['executed', 'Approved by a person'],
    ['verified', 'Approved by a person'],
    ['verification_failed', 'Approved by a person'],
    ['failed', 'Approved by a person'],
  ] as const)('says a human must approve it, or that a person did (%s)', async (status, badge) => {
    setup([makeAction({ status })])
    expect(await screen.findByText(badge)).toBeTruthy()
  })

  it('shows the action, target, params, rationale, expected effect and risk', async () => {
    setup([makeAction({ params: { replicas: 2 } })])
    await screen.findByText('Requires human approval')
    expect(screen.getByRole('heading', { name: /rollback deployment on payment/i })).toBeTruthy()
    expect(screen.getByText('Rolling payment back to 1.4.0 removes the rounding regression.')).toBeTruthy()
    expect(screen.getByText('Payment 5xx drops to zero.')).toBeTruthy()
    expect(screen.getByText(/low risk/i)).toBeTruthy()
    expect(screen.getByText('replicas')).toBeTruthy()
  })

  it('keeps the cards when a later refresh fails, and says the refresh failed', async () => {
    const { client } = setup([makeAction()])
    await screen.findByRole('button', { name: 'Approve rollback' })
    vi.mocked(listActions).mockRejectedValue(new TypeError('Failed to fetch'))
    await act(async () => {
      await client.refetchQueries({ queryKey: queryKeys.actions(s7IncidentId) })
    })
    expect(await screen.findByText(/couldn't refresh the actions/i)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Approve rollback' })).toBeTruthy()
  })

  it('says why when there is no action to approve', async () => {
    setup([])
    expect(await screen.findByText(/no remediation action has been proposed/i)).toBeTruthy()
  })
})

describe('dry-run', () => {
  it('sends one request, shows loading, then that it is queued', async () => {
    let resolve!: (a: ActionRecord) => void
    vi.mocked(dryRunAction).mockImplementation(() => new Promise((r) => (resolve = r)))
    const { user } = setup([makeAction({ status: 'proposed', dry_run_diff: null, action_hash: null })])
    await user.dblClick(await screen.findByRole('button', { name: 'Request dry-run' }))
    expect(dryRunAction).toHaveBeenCalledTimes(1)
    expect(dryRunAction).toHaveBeenCalledWith(ACTION_ID)
    expect(await screen.findByText(/requesting the dry-run/i)).toBeTruthy()
    await act(async () => resolve(makeAction({ status: 'proposed', dry_run_diff: null, action_hash: null })))
    expect(await screen.findByText(/dry-run is queued/i)).toBeTruthy()
  })

  it('lets only one dry-run request through when two clicks land in the same tick', async () => {
    vi.mocked(dryRunAction).mockImplementation(() => new Promise(() => {}))
    setup([makeAction({ status: 'proposed', dry_run_diff: null, action_hash: null })])
    const button = await screen.findByRole('button', { name: 'Request dry-run' })
    button.click()
    button.click()
    await new Promise((r) => setTimeout(r, 100))
    expect(dryRunAction).toHaveBeenCalledTimes(1)
  })

  it('shows the request error in plain text', async () => {
    vi.mocked(dryRunAction).mockRejectedValue(new ApiError(503, 'worker is not accepting jobs'))
    const { user } = setup([makeAction({ status: 'proposed', dry_run_diff: null, action_hash: null })])
    await user.click(await screen.findByRole('button', { name: 'Request dry-run' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('worker is not accepting jobs')
    expect(dryRunAction).toHaveBeenCalledTimes(1)
  })

  it("shows the executor's refusal when the dry-run was refused", async () => {
    setup([
      makeAction({
        status: 'proposed',
        action_hash: null,
        dry_run_diff: { refused: 'stale_approval', reason: 'payment is no longer at revision 28' },
      }),
    ])
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('payment is no longer at revision 28')
    expect(screen.getByRole('button', { name: 'Request dry-run' })).toBeTruthy()
  })

  it('shows the before and after diff in the mono face, with scope and warnings', async () => {
    setup([makeAction({ dry_run_diff: { ...makeAction().dry_run_diff, warnings: ['one pod is not ready'] } })])
    const added = await screen.findByText('+ image (payment): shoplite:payment-1.4.0')
    expect(added.closest('pre')?.className).toContain('font-mono')
    expect(screen.getByText('- image (payment): shoplite:payment-1.5.0')).toBeTruthy()
    expect(screen.getByText('Deployment/payment')).toBeTruthy()
    expect(screen.getByText('one pod is not ready')).toBeTruthy()
  })
})

describe('approval dialog', () => {
  it('never pre-fills or hints the target', async () => {
    const { user } = setup()
    const dialog = await openApproval(user)
    const input = within(dialog).getByPlaceholderText('Service name') as HTMLInputElement
    expect(input.value).toBe('')
    expect(input.getAttribute('placeholder')).toBe('Service name')
    expect(targetField(dialog)).toBe(input)
    const label = dialog.querySelector(`label[for="${input.id}"]`)
    expect(label?.textContent).not.toMatch(/payment/i)
  })

  it('repeats the action and the diff', async () => {
    const { user } = setup()
    const dialog = await openApproval(user)
    expect(within(dialog).getByText(/rollback deployment on payment/i)).toBeTruthy()
    expect(within(dialog).getByText('+ image (payment): shoplite:payment-1.4.0')).toBeTruthy()
  })

  it('keeps Approve disabled until every condition holds, and says which is missing', async () => {
    const { user } = setup()
    const dialog = await openApproval(user)
    const submit = submitButton(dialog)
    const missing = () => within(dialog).getByRole('list', { name: /still needed/i }).textContent ?? ''

    expect((submit as HTMLButtonElement).disabled).toBe(true)
    expect(missing()).toContain('Type the target name exactly')
    expect(missing()).toContain('Write a reason')

    await user.type(targetField(dialog), 'payment')
    expect((submit as HTMLButtonElement).disabled).toBe(true)
    expect(missing()).not.toContain('Type the target name exactly')
    expect(missing()).toContain('Write a reason')

    await user.type(reasonField(dialog), '   ')
    expect((submit as HTMLButtonElement).disabled).toBe(true)

    await user.clear(targetField(dialog))
    await user.type(reasonField(dialog), 'Confirmed.')
    expect((submit as HTMLButtonElement).disabled).toBe(true)
    expect(missing()).toContain('Type the target name exactly')

    await user.type(targetField(dialog), 'payment')
    expect((submit as HTMLButtonElement).disabled).toBe(false)
  })

  it.each(['Payment', 'PAYMENT', 'payment ', ' payment', 'pay ment', 'paymen', 'payment2'])(
    'does not accept the near miss %j',
    async (typed) => {
      const { user } = setup()
      const dialog = await openApproval(user)
      await user.type(reasonField(dialog), 'Confirmed.')
      await user.type(targetField(dialog), typed)
      expect((submitButton(dialog) as HTMLButtonElement).disabled).toBe(true)
    },
  )

  it('closes the gate again when the dry-run result changes under it', async () => {
    const { user, client } = setup()
    const dialog = await openApproval(user)
    await user.type(targetField(dialog), 'payment')
    await user.type(reasonField(dialog), 'Confirmed.')
    expect((submitButton(dialog) as HTMLButtonElement).disabled).toBe(false)

    // The cache tells subscribers on the next tick, so wait for the page to follow it.
    act(() => {
      client.setQueryData(queryKeys.actions(s7IncidentId), [makeAction({ action_hash: 'a'.repeat(64) })])
    })
    await waitFor(() => expect((submitButton(dialog) as HTMLButtonElement).disabled).toBe(true))
    expect(within(dialog).getByRole('list', { name: /still needed/i }).textContent).toMatch(/dry-run/i)

    act(() => {
      client.setQueryData(queryKeys.actions(s7IncidentId), [makeAction({ action_hash: ACTION_HASH })])
    })
    await waitFor(() => expect((submitButton(dialog) as HTMLButtonElement).disabled).toBe(false))

    act(() => {
      client.setQueryData(queryKeys.actions(s7IncidentId), [makeAction({ status: 'blocked' })])
    })
    await waitFor(() => expect((submitButton(dialog) as HTMLButtonElement).disabled).toBe(true))
  })

  it('sends one approve request on a double click, then one execute', async () => {
    let resolveApprove!: (a: ActionRecord) => void
    vi.mocked(approveAction).mockImplementation(async () => {
      const a = await new Promise<ActionRecord>((r) => (resolveApprove = r))
      server = [a]
      return a
    })
    vi.mocked(executeAction).mockImplementation(async () => {
      server = [executingRecord]
      return executingRecord
    })
    const { user } = setup()
    const dialog = await openApproval(user)
    await user.type(targetField(dialog), 'payment')
    await user.type(reasonField(dialog), 'Confirmed.')
    const submit = submitButton(dialog)

    await user.dblClick(submit)
    fireEvent.click(submit)
    fireEvent.click(submit)
    expect(approveAction).toHaveBeenCalledTimes(1)
    expect(approveAction).toHaveBeenCalledWith(ACTION_ID, { typed_target: 'payment', reason: 'Confirmed.' })
    expect(executeAction).not.toHaveBeenCalled()

    await act(async () => resolveApprove(approvedRecord))
    await waitFor(() => expect(executeAction).toHaveBeenCalledTimes(1))
    expect(executeAction).toHaveBeenCalledWith(ACTION_ID)
    expect(approveAction).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('lets only one request through when two clicks land in the same tick', async () => {
    // Before React has redrawn the button as busy, a second click still reaches the handler.
    vi.mocked(approveAction).mockImplementation(() => new Promise(() => {}))
    const { user } = setup()
    const dialog = await openApproval(user)
    await user.type(targetField(dialog), 'payment')
    await user.type(reasonField(dialog), 'Confirmed.')
    const submit = submitButton(dialog)

    submit.click()
    submit.click()
    submit.click()
    await new Promise((r) => setTimeout(r, 100))
    expect(approveAction).toHaveBeenCalledTimes(1)
  })

  it("shows the server's refusal and never retries on its own", async () => {
    vi.mocked(approveAction).mockRejectedValue(
      new ApiError(409, 'stored action_hash does not match canonical action payload', 'action_hash_mismatch'),
    )
    const { user } = setup()
    const dialog = await openApproval(user)
    await user.type(targetField(dialog), 'payment')
    await user.type(reasonField(dialog), 'Confirmed.')
    await user.click(submitButton(dialog))

    const alert = await within(dialog).findByRole('alert')
    expect(alert.textContent).toContain('stored action_hash does not match canonical action payload')
    await new Promise((r) => setTimeout(r, 600))
    expect(approveAction).toHaveBeenCalledTimes(1)
    expect(executeAction).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog')).toBeTruthy()
  })

  it('keeps the card on approved when execute is refused, shows why, and waits for a person', async () => {
    vi.mocked(approveAction).mockImplementation(async () => {
      server = [approvedRecord]
      return approvedRecord
    })
    vi.mocked(executeAction).mockRejectedValue(
      new ApiError(409, "cannot execute action when status is 'executing' (allowed: approved)", 'invalid_transition'),
    )
    const { user } = setup()
    const dialog = await openApproval(user)
    await user.type(targetField(dialog), 'payment')
    await user.type(reasonField(dialog), 'Confirmed.')
    await user.click(submitButton(dialog))

    const note = await screen.findByText(/cannot execute action when status is 'executing'/i)
    expect(note.closest('[role="alert"]')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Execute approved action' })).toBeTruthy()
    await new Promise((r) => setTimeout(r, 600))
    expect(executeAction).toHaveBeenCalledTimes(1)
    expect(approveAction).toHaveBeenCalledTimes(1)
  })

  it('an expired token is not offered again: Execute goes and the card says why', async () => {
    vi.mocked(approveAction).mockImplementation(async () => {
      server = [approvedRecord]
      return approvedRecord
    })
    vi.mocked(executeAction).mockRejectedValue(
      new ApiError(409, 'stored approval token has expired', 'approval_token_expired'),
    )
    const { user } = setup()
    const dialog = await openApproval(user)
    await user.type(targetField(dialog), 'payment')
    await user.type(reasonField(dialog), 'Confirmed.')
    await user.click(submitButton(dialog))

    expect(await screen.findByText(/the server reports this approval as expired/i)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Execute approved action' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Cancel action' })).toBeTruthy()
    await new Promise((r) => setTimeout(r, 600))
    expect(executeAction).toHaveBeenCalledTimes(1)
    expect(approveAction).toHaveBeenCalledTimes(1)
  })

  it('traps focus inside the dialog and gives it back to the opener on Escape', async () => {
    const { user } = setup()
    const opener = await screen.findByRole('button', { name: 'Approve rollback' })
    await user.click(opener)
    const dialog = await screen.findByRole('dialog')
    for (let i = 0; i < 12; i += 1) {
      await user.tab()
      expect(dialog.contains(document.activeElement)).toBe(true)
    }
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(document.activeElement).toBe(opener)
  })
})

describe('block and cancel', () => {
  it('block needs a reason and sends one request', async () => {
    let resolve!: (a: ActionRecord) => void
    vi.mocked(decideAction).mockImplementation(() => new Promise((r) => (resolve = r)))
    const { user } = setup()
    await user.click(await screen.findByRole('button', { name: 'Block action' }))
    const confirm = screen.getByRole('button', { name: 'Confirm block' }) as HTMLButtonElement
    expect(confirm.disabled).toBe(true)
    await user.type(screen.getByLabelText(/reason to block/i), '  ')
    expect(confirm.disabled).toBe(true)
    await user.type(screen.getByLabelText(/reason to block/i), 'Wrong service.')
    await user.dblClick(confirm)
    fireEvent.click(confirm)
    expect(decideAction).toHaveBeenCalledTimes(1)
    expect(decideAction).toHaveBeenCalledWith(ACTION_ID, { decision: 'block', reason: 'Wrong service.' })
    await act(async () => resolve(makeAction({ status: 'blocked' })))
  })

  it('shows a refused cancel and does not retry', async () => {
    vi.mocked(decideAction).mockRejectedValue(
      new ApiError(409, "cannot cancel action when status is 'executing'", 'invalid_transition'),
    )
    const { user } = setup([approvedRecord])
    await user.click(await screen.findByRole('button', { name: 'Cancel action' }))
    await user.type(screen.getByLabelText(/reason to cancel/i), 'Changed my mind.')
    await user.click(screen.getByRole('button', { name: 'Confirm cancel' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain("cannot cancel action when status is 'executing'")
    await new Promise((r) => setTimeout(r, 600))
    expect(decideAction).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['proposed', true, true],
    ['dry_run_done', true, true],
    ['approved', false, true],
    ['executing', false, false],
    ['executed', false, false],
    ['verified', false, false],
    ['verification_failed', false, false],
    ['failed', false, false],
  ] as const)('%s: block %s, cancel %s', async (status, block, cancel) => {
    setup([makeAction({ status, latest_approval: APPROVAL })])
    await screen.findByText(/^(Requires human approval|Approved by a person)$/)
    expect(!!screen.queryByRole('button', { name: 'Block action' })).toBe(block)
    expect(!!screen.queryByRole('button', { name: 'Cancel action' })).toBe(cancel)
  })

  it('shows who decided, when and why', async () => {
    setup([
      makeAction({
        status: 'blocked',
        latest_approval: {
          ...APPROVAL,
          decision: 'block',
          typed_target: null,
          reason: 'This is the wrong service.',
          created_at: '2026-12-13T13:44:43Z',
        },
      }),
    ])
    const record = await screen.findByRole('region', { name: 'Decision' })
    expect(record.textContent).toMatch(/blocked/i)
    // No review names this user, so the record says when, never the ID.
    expect(record.textContent).toContain('Blocked at 13 Dec 2026, 19:14:43 IST')
    expect(record.textContent).not.toMatch(/ by /)
    expect(record.textContent).not.toContain('d3c3b75b')
    expect(record.textContent).toContain('13 Dec 2026, 19:14:43 IST')
    expect(record.textContent).toContain('This is the wrong service.')
  })
})

describe('progress', () => {
  const progress = () => screen.getByRole('region', { name: 'Execution progress' })

  it('follows the backend status and nothing else', async () => {
    const { client } = setup([approvedRecord])
    await screen.findByText('Approved by a person')
    expect(within(progress()).getByRole('status').textContent).toMatch(/approved/i)

    act(() => client.setQueryData(queryKeys.actions(s7IncidentId), [executingRecord]))
    await waitFor(() => expect(within(progress()).getByRole('status').textContent).toMatch(/executing/i))

    act(() =>
      client.setQueryData(queryKeys.actions(s7IncidentId), [
        makeAction({ status: 'executed', ...EXECUTED, latest_approval: APPROVAL, verification: verification() }),
      ]),
    )
    await waitFor(() => expect(within(progress()).getByRole('status').textContent).toMatch(/verifying/i))
  })

  it('shows current values against the thresholds while verifying', async () => {
    setup([makeAction({ status: 'executed', ...EXECUTED, latest_approval: APPROVAL, verification: verification() })])
    await screen.findByText('Approved by a person')
    const text = progress().textContent ?? ''
    expect(text).toContain('61.7%')
    expect(text).toMatch(/needs.*1%/i)
    expect(text).toContain('no data')
  })

  it('still says verifying when the countdown has reached zero and the backend has not decided', async () => {
    setup([
      makeAction({
        status: 'executed',
        ...EXECUTED,
        latest_approval: APPROVAL,
        verification: verification({ deadline_at: LONG_PAST }),
      }),
    ])
    await screen.findByText('Approved by a person')
    expect(within(progress()).getByRole('timer').textContent).toBe('0:00')
    expect(within(progress()).getByRole('status').textContent).toMatch(/verifying/i)
    expect(progress().textContent).toMatch(/waiting for the backend/i)
    expect(screen.queryAllByText('Not verified')).toHaveLength(0)
    expect(screen.queryAllByText('Confirmed by remediation')).toHaveLength(0)
    expect(screen.queryByRole('heading', { name: 'Unknown' })).toBeNull()
    expect(document.querySelector('[class*="healthy"]')).toBeNull()
  })

  it('announces a status change, not every countdown tick', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date('2026-12-13T13:48:40Z'))
    const client = setupCached(
      makeAction({
        status: 'executed',
        ...EXECUTED,
        latest_approval: APPROVAL,
        verification: verification({ deadline_at: '2026-12-13T13:53:39Z' }),
      }),
    )
    const region = progress()
    const status = within(region).getByRole('status')
    const timer = within(region).getByRole('timer')
    expect(timer.getAttribute('aria-live')).toBe('off')
    expect(timer.closest('[role="status"], [aria-live="polite"], [aria-live="assertive"]')).toBeNull()
    expect(timer.textContent).toBe('4:59')
    const before = status.textContent

    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(timer.textContent).toBe('4:54')
    expect(status.textContent).toBe(before)

    act(() =>
      client.setQueryData(queryKeys.actions(s7IncidentId), [
        makeAction({
          status: 'verification_failed',
          ...EXECUTED,
          latest_approval: APPROVAL,
          verification: verification({ outcome: 'not_verified', reason: 'payment 5xx ratio 61.7% (needs < 1%)' }),
        }),
      ]),
    )
    await waitFor(() =>
      expect(within(progress()).getByRole('status').textContent).toMatch(/not verified/i),
    )
  })
})

describe('outcome', () => {
  const finished = {
    ...EXECUTED,
    latest_approval: APPROVAL,
  }
  const healthyMarks = () => document.querySelectorAll('[class*="healthy"]')

  it('is green only when the backend confirmed it by remediation', async () => {
    setup([
      makeAction({
        ...finished,
        status: 'verified',
        verified_at: '2026-12-13T13:51:15Z',
        verification: verification({
          outcome: 'verified',
          finished_at: '2026-12-13T13:51:15Z',
          reason: 'payment, order, gateway healthy for 30 s',
        }),
      }),
    ])
    expect(await screen.findByRole('heading', { name: 'Finished: confirmed by remediation' })).toBeTruthy()
    expect(screen.getByText('payment, order, gateway healthy for 30 s')).toBeTruthy()
    expect(healthyMarks().length).toBeGreaterThan(0)
    // Green is a border and an icon stroke, never the colour of text.
    for (const el of healthyMarks()) {
      if (el.namespaceURI !== 'http://www.w3.org/2000/svg') {
        expect(el.getAttribute('class')).not.toMatch(/(^|\s)text-healthy/)
      }
    }
  })

  it.each([
    ['not_verified', 'Not verified', 'payment 5xx ratio 7.0% (needs < 1%)', 'Check the other ranked hypotheses'],
    ['unknown', 'Unknown', 'no series for gateway', 'Restart the load generator, then verify again'],
  ] as const)('%s is never green and shows its reason and next step', async (outcome, heading, reason, next) => {
    setup([
      makeAction({
        ...finished,
        status: 'verification_failed',
        verification: verification({
          outcome,
          reason,
          next_step: next,
          finished_at: '2026-12-13T13:53:39Z',
        }),
      }),
    ])
    expect(await screen.findByRole('heading', { name: heading })).toBeTruthy()
    expect(screen.getByText(reason)).toBeTruthy()
    expect(screen.getByText(next)).toBeTruthy()
    expect(healthyMarks().length).toBe(0)
  })

  it('a failed execution is never green and shows the executor reason', async () => {
    setup([
      makeAction({
        ...finished,
        status: 'failed',
        result: { outcome: 'refused', code: 'stale_approval', reason: 'payment is no longer at revision 28' },
      }),
    ])
    expect(await screen.findByRole('heading', { name: 'Execution failed' })).toBeTruthy()
    expect(screen.getByText(/payment is no longer at revision 28/)).toBeTruthy()
    expect(healthyMarks().length).toBe(0)
  })

  it('does not trust a verified status the verification record does not back', async () => {
    setup([
      makeAction({
        ...finished,
        status: 'verified',
        verified_at: '2026-12-13T13:51:15Z',
        verification: verification({ outcome: 'unknown', reason: 'no data' }),
      }),
    ])
    await screen.findByText('Approved by a person')
    expect(screen.queryAllByText('Confirmed by remediation')).toHaveLength(0)
    expect(screen.getByRole('heading', { name: 'Unknown' })).toBeTruthy()
    expect(healthyMarks().length).toBe(0)
  })
})
