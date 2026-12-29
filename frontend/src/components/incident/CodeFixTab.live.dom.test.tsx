import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { sampleCode, sampleFix } from '@/mocks/codefix'
import { CodeFixTab } from './CodeFixTab'

vi.mock('@/lib/config', () => ({ USE_MOCKS: false, API_BASE_URL: '' }))
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
const UUID_1 = '10000000-0000-4000-8000-000000000001'
const UUID_2 = '20000000-0000-4000-8000-000000000002'
const DRAFT_SHA256 = '04c007acb557f77793ba025395bc286ba9623a6466bea95bd93761f2de733354'
const FULL_RELEASE_SHA = 'ec05ac0d1234567890abcdef1234567890abcdef'
const absence = () =>
  Response.json(
    { error: { code: 'not_found', message: 'no code fix for this investigation' } },
    { status: 404 },
  )
function workspace(
  lookup: (url: string) => Response,
  generate: (url: string, init?: RequestInit) => Response | Promise<Response> = vi.fn(),
  codeLookup: (url: string) => Response = () => Response.json({ ...sampleCode, trigger: null }),
) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return generate(url, init)
    if (url.endsWith('/code')) return codeLookup(url)
    return lookup(url)
  })
  vi.stubGlobal('fetch', fetchMock)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (id: string) => (
    <QueryClientProvider client={client}>
      <CodeFixTab investigationId={id} evidence={[]} onSelectEvidence={vi.fn()} />
    </QueryClientProvider>
  )
  const result = render(view(UUID_1))
  return Object.assign((id: string) => result.rerender(view(id)), {
    fetchMock,
    unmount: result.unmount,
    switchTo: (id: string) => result.rerender(view(id)),
  })
}

it('preserves a correction arriving before dispatch', async () => {
  let saved = false
  const post = vi.fn()
  workspace(() => (saved ? Response.json(sampleFix) : absence()), post)
  const draft = await screen.findByRole('button', { name: 'Draft a fix' })
  saved = true
  fireEvent.click(draft)
  await screen.findByText(sampleFix.explanation)
  expect(post).not.toHaveBeenCalled()
})
it('retains the returned correction after remount and a failed refresh', async () => {
  let finish!: (res: Response) => void
  let failed = false
  const post = vi.fn(
    () =>
      new Promise<Response>((done) => {
        finish = done
      }),
  )
  const switchTo = workspace(() => (failed ? new Response('', { status: 500 }) : absence()), post)
  const button = await screen.findByRole('button', { name: 'Draft a fix' })
  fireEvent.click(button)
  fireEvent.click(button)
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
  switchTo('other')
  await screen.findByRole('button', { name: 'Draft a fix' })
  switchTo('10000000-0000-4000-8000-000000000001')
  failed = true
  await act(async () => finish(Response.json(sampleFix)))
  await screen.findByText(sampleFix.explanation)
  expect(post).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: 'Draft a fix' })).toBeNull()
})
it('blocks an uncertain write across navigation until a status refresh', async () => {
  const post = vi.fn().mockRejectedValue(Error('Connection lost'))
  const switchTo = workspace(absence, post)
  fireEvent.click(await screen.findByRole('button', { name: 'Draft a fix' }))
  await screen.findByText(/Connection lost/)
  switchTo('other')
  switchTo('10000000-0000-4000-8000-000000000001')
  const refresh = await screen.findByRole('button', { name: 'Refresh status' })
  expect(screen.getByRole('button', { name: 'Draft a fix' }).matches(':disabled')).toBe(true)
  fireEvent.click(refresh)
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Draft a fix' }).matches(':disabled')).toBe(false),
  )
  expect(post).toHaveBeenCalledTimes(1)
})
it.each(['waiting', 'passed', 'failed'])(
  'reads a saved GitHub PR with CI %s and waits for deployment',
  async (checks) => {
    const post = vi.fn()
    workspace(
      () =>
        Response.json({
          ...sampleFix,
          status: 'proven',
          branch: 'review/one',
          pull_request: { url: 'https://github.com/team/shop/pull/1', checks, merged: true },
        }),
      post,
    )
    await screen.findByText('CI checks: ' + checks)
    expect(screen.getByText('Merged')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'View pull request on GitHub' }).getAttribute('rel')).toContain('noopener')
    expect(screen.getByText(/Waiting for confirmation that the corrected code has been deployed/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Open pull request' })).toBeNull()
    expect(post).not.toHaveBeenCalled()
  },
)
it('shows stored refusal reasons and failed checks after an explicit request', async () => {
  const refused = {
    ...sampleFix,
    status: 'refused',
    reason: 'Too many changed lines',
    checks: [{ name: 'Change size', ok: false }],
  }
  let stored = false
  const post = vi.fn(() => {
    stored = true
    return Response.json(refused)
  })
  workspace(() => (stored ? Response.json(refused) : absence()), post)
  fireEvent.click(await screen.findByRole('button', { name: 'Draft a fix' }))
  await screen.findByText('Failed — Change size')
  expect(screen.getAllByText('Too many changed lines').length).toBeGreaterThan(0)
  expect(screen.queryByText('Draft a fix')).toBeNull()
  expect(screen.queryByText('Sample data')).toBeNull()
  expect(post).toHaveBeenCalledTimes(1)
})

it('requires a successful fresh lookup before dispatching', async () => {
  let blocked = false
  const post = vi.fn()
  workspace(() => (blocked ? new Response('', { status: 503 }) : absence()), post)
  const button = await screen.findByRole('button', { name: 'Draft a fix' })
  blocked = true
  fireEvent.click(button)
  await screen.findByText(/Could not load the current fix/)
  expect(screen.queryByRole('button', { name: 'Draft a fix' })).toBeNull()
  expect(post).not.toHaveBeenCalled()
})

it('reconciles a lost approval with completed proof and never creates a PR', async () => {
  let saved = false
  const post = vi.fn(() => {
    saved = true
    throw Error('Lost approval')
  })
  workspace(
    () =>
      Response.json(
        saved ? { ...sampleFix, status: 'proven', approved_by: 'reviewer', branch: 'fix/example' } : sampleFix,
      ),
    post,
  )
  fireEvent.change(await screen.findByLabelText(/Type inventory/), { target: { value: 'inventory' } })
  const approve = screen.getByText('Approve')
  fireEvent.click(approve)
  fireEvent.click(approve)
  fireEvent.click(await screen.findByText('Refresh status'))
  await screen.findByText(/handled manually/)
  expect(screen.getByText('fix/example')).toBeTruthy()
  expect(screen.queryByText('Open pull request')).toBeNull()
  expect(post).toHaveBeenCalledTimes(1)
})

it.each(['approve', 'reject'])('refreshes stored state after live %s', async (action) => {
  let decided = false
  const approve = action === 'approve'
  const post = vi.fn(() => {
    decided = true
    return Response.json(
      { ...sampleFix, status: approve ? 'testing' : 'rejected', approved_by: approve ? 'reviewer' : null },
      { status: approve ? 202 : 200 },
    )
  })
  workspace(
    () =>
      Response.json(
        decided
          ? {
              ...sampleFix,
              status: approve ? 'proven' : 'rejected',
              approved_by: approve ? 'reviewer' : null,
              reason: approve ? null : 'Needs review',
            }
          : sampleFix,
      ),
    post,
  )
  fireEvent.change(await screen.findByLabelText(approve ? /Type inventory/ : /Reason for rejection/), {
    target: { value: approve ? 'inventory' : 'Needs review' },
  })
  fireEvent.click(screen.getByText(approve ? 'Approve' : 'Reject'))
  await screen.findByText(approve ? 'Proven' : 'Needs review')
  expect(post).toHaveBeenCalledTimes(1)
  expect(screen.queryByText('Approve')).toBeNull()
})

it('sends exact approve body, handles HTTP 202, polls until proven/not_proven, and cleans up timers', async () => {
  vi.useFakeTimers()
  const flush = async (ms = 0) => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }
  const saved = { ...sampleFix, draft_hash: DRAFT_SHA256 }
  let fixState = saved
  const postCalls: Array<{ url: string; body: unknown }> = []
  const switchTo = workspace(
    () => Response.json(fixState),
    (url, init) => {
      postCalls.push({ url, body: JSON.parse(String(init?.body)) })
      fixState = { ...saved, status: 'testing', approved_by: 'reviewer' }
      return Response.json(fixState, { status: 202 })
    },
  )

  await flush()
  fireEvent.change(screen.getByLabelText(/Type inventory/), { target: { value: 'inventory' } })
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
  await flush()

  expect(postCalls).toEqual([
    {
      url: `/api/investigations/${UUID_1}/code-fix/approve`,
      body: { typed_target: 'inventory', draft_hash: DRAFT_SHA256 },
    },
  ])
  expect(screen.getByText('Testing in progress.')).toBeTruthy()

  // First 2s poll while testing is still running
  await flush(2050)
  const getsAfterFirstPoll = switchTo.fetchMock.mock.calls.filter(
    ([u, i]) => u === `/api/investigations/${UUID_1}/code-fix` && (!i?.method || i.method === 'GET'),
  ).length
  expect(getsAfterFirstPoll).toBe(4)

  // Next 2s poll reaches terminal 'proven' state with test outputs and branch
  fixState = {
    ...saved,
    status: 'proven',
    approved_by: 'reviewer',
    branch: 'fix/INC-0042',
    runs: {
      new_test_before: { ok: false, summary: '1 failed', output: 'TypeError on None' },
      new_test_after: { ok: true, summary: '1 passed', output: 'ok' },
      all_tests_after: { ok: true, summary: '2 passed', output: '2 passed' },
    },
  }
  await flush(2050)
  expect(screen.getByText('Testing completed successfully.')).toBeTruthy()
  expect(screen.getByText('Proven')).toBeTruthy()

  // Terminal state stops polling
  const getsAtTerminal = switchTo.fetchMock.mock.calls.length
  await flush(10_000)
  expect(switchTo.fetchMock.mock.calls.length).toBe(getsAtTerminal)

  // Investigation switch and unmount clean up polling timers
  fixState = { ...saved, status: 'testing', approved_by: 'reviewer' }
  switchTo.switchTo(UUID_2)
  await flush(50)
  const callsAfterSwitch = switchTo.fetchMock.mock.calls.length
  await flush(2050)
  expect(
    switchTo.fetchMock.mock.calls.slice(callsAfterSwitch).every(([u]) => String(u).includes(UUID_2)),
  ).toBe(true)

  const callsBeforeUnmount = switchTo.fetchMock.mock.calls.length
  switchTo.unmount()
  await flush(10_000)
  expect(switchTo.fetchMock.mock.calls.length).toBe(callsBeforeUnmount)
})

it('stops polling when testing ends as not_proven', async () => {
  vi.useFakeTimers()
  const flush = async (ms = 0) => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
    })
  }
  const saved = { ...sampleFix, draft_hash: DRAFT_SHA256 }
  let fixState = saved
  const ctl = workspace(
    () => Response.json(fixState),
    () => {
      fixState = { ...saved, status: 'testing', approved_by: 'reviewer' }
      return Response.json(fixState, { status: 202 })
    },
  )

  await flush(50)
  fireEvent.change(screen.getByLabelText(/Type inventory/), { target: { value: 'inventory' } })
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
  await flush(50)

  fixState = {
    ...saved,
    status: 'not_proven',
    approved_by: 'reviewer',
    reason: 'all_tests_after: 1 failed',
    branch: 'fix/INC-0042',
    runs: {
      new_test_before: { ok: false, summary: '1 failed', output: 'TypeError' },
      new_test_after: { ok: true, summary: '1 passed', output: 'passed' },
      all_tests_after: { ok: false, summary: '1 failed', output: 'regression' },
    },
  }
  await flush(2050)
  expect(screen.getByText('Correction could not be verified.')).toBeTruthy()
  expect(screen.getByText('Not proven')).toBeTruthy()
  const callsAtTerminal = ctl.fetchMock.mock.calls.length
  await flush(10_000)
  expect(ctl.fetchMock.mock.calls.length).toBe(callsAtTerminal)
})

it('sends exact reject body and handles HTTP 200', async () => {
  const postCalls: Array<{ url: string; body: unknown }> = []
  let fixState = { ...sampleFix, draft_hash: DRAFT_SHA256 }
  workspace(
    () => Response.json(fixState),
    (url, init) => {
      postCalls.push({ url, body: JSON.parse(String(init?.body)) })
      fixState = { ...fixState, status: 'rejected', reason: 'Guard belongs in caller' }
      return Response.json(fixState, { status: 200 })
    },
  )

  fireEvent.change(await screen.findByLabelText(/Reason for rejection/), {
    target: { value: 'Guard belongs in caller' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
  await screen.findByText('Draft rejected.')
  expect(screen.getByText('Guard belongs in caller')).toBeTruthy()
  expect(postCalls).toEqual([
    {
      url: `/api/investigations/${UUID_1}/code-fix/reject`,
      body: { reason: 'Guard belongs in caller' },
    },
  ])
})

it.each([
  [
    401,
    'unauthorized',
    'Code-fix decisions are off: there is no real login. For a local demo only, set RT_CODE_FIX_DEV_APPROVAL=true and restart the API; the development approver is then recorded.',
  ],
  [403, 'forbidden', 'requires role in approver'],
  [404, 'not_found', 'No code fix for this investigation'],
  [409, 'conflict', 'This fix is no longer awaiting approval'],
  [422, 'validation_error', 'Type the diagnosed service name exactly'],
  [503, 'service_unavailable', 'no active responder user found in users table'],
] as const)('displays exact server message on HTTP %s for approve and reject', async (status, code, message) => {
  const post = vi.fn(() => Response.json({ error: { code, message } }, { status }))
  workspace(() => Response.json({ ...sampleFix, draft_hash: DRAFT_SHA256 }), post)

  fireEvent.change(await screen.findByLabelText(/Type inventory/), { target: { value: 'inventory' } })
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }))

  const alert = await screen.findByRole('alert')
  expect(alert.textContent).toBe(message)
  expect(alert.textContent).not.toContain('Could not confirm the result')

  // Refresh unlocks and verify reject displays exact server message too
  fireEvent.click(screen.getByRole('button', { name: 'Refresh status' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Reject' }).matches(':disabled')).toBe(true))
  fireEvent.change(screen.getByLabelText(/Reason for rejection/), { target: { value: 'Not minimal' } })
  fireEvent.click(screen.getByRole('button', { name: 'Reject' }))

  const rejectAlert = await screen.findByRole('alert')
  expect(rejectAlert.textContent).toBe(message)
  expect(post).toHaveBeenCalledTimes(2)
  expect(JSON.stringify(post.mock.calls)).not.toContain('RT_CODE_FIX_DEV_APPROVAL')
})

it.each([
  [401, 'unauthorized', 'Authentication required'],
  [403, 'forbidden', 'Access denied'],
  [404, 'not_found', 'investigation not found'],
  [503, 'service_unavailable', 'Fix store unavailable'],
] as const)('displays exact server message when GET code-fix fails with HTTP %s', async (status, code, message) => {
  workspace(() => Response.json({ error: { code, message } }, { status }))
  await screen.findByText(new RegExp(message))
  expect(screen.queryByRole('button', { name: 'Draft a fix' })).toBeNull()
})

it('renders proven backend payload with draft hash, test results, nullable fields, and no draft overwrite or PR button', async () => {
  const post = vi.fn()
  const provenPayload = {
    status: 'proven',
    reason: null,
    explanation: 'Guard None discount_percent values before arithmetic.',
    path: 'shoplite/services/inventory.py',
    before: [{ n: 35, text: '    return price_cents - price_cents * discount_percent // 100' }],
    after: [
      { n: 35, text: '    if discount_percent is None:' },
      { n: 36, text: '        discount_percent = 0' },
      { n: 37, text: '    return price_cents - price_cents * discount_percent // 100' },
    ],
    test_name: 'test_an_empty_discount_means_full_price',
    test_code:
      'from shoplite.services.inventory import quoted_price\ndef test_an_empty_discount_means_full_price():\n    assert quoted_price(1200, None) == 1200\n',
    checks: [{ name: 'Only the failing file changes', ok: true }],
    draft_hash: DRAFT_SHA256,
    approved_by: 'reviewer',
    branch: 'fix/INC-0042',
    pull_request: null,
    runs: {
      new_test_before: { ok: false, summary: '1 failed', output: "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'" },
      new_test_after: { ok: true, summary: '1 passed', output: '1 passed in 0.02s' },
      all_tests_after: { ok: true, summary: '8 passed', output: '8 passed in 0.14s' },
    },
  }
  const codePayload = {
    ...sampleCode,
    change: {
      old_commit: null,
      new_commit: FULL_RELEASE_SHA,
      author: null,
      message: null,
      removed_by_rollback: [],
    },
    location: {
      ...sampleCode.location!,
      evidence_id: null,
    },
    trigger: {
      ...sampleCode.trigger!,
      value: null,
      examples: [],
      examples_total: 0,
    },
  }

  workspace(
    () => Response.json(provenPayload),
    post,
    () => Response.json(codePayload),
  )

  await screen.findByText('Testing completed successfully.')
  expect(screen.getByText('Proven')).toBeTruthy()
  expect(screen.getByText('Approved by reviewer')).toBeTruthy()
  expect(screen.getByText('fix/INC-0042')).toBeTruthy()
  expect(screen.getByText('Correction verified. Pull request creation is handled manually by the maintainer.')).toBeTruthy()
  expect(screen.getByText('1 failed')).toBeTruthy()
  expect(screen.getByText('1 passed')).toBeTruthy()
  expect(screen.getByText('8 passed')).toBeTruthy()
  expect(screen.getByText('Unknown')).toBeTruthy()
  expect(screen.getByText(/Unknown author/)).toBeTruthy()
  expect(screen.getByText(/No commit message/)).toBeTruthy()
  expect(screen.getByText('No log linked.')).toBeTruthy()
  expect(screen.getByText('empty')).toBeTruthy()
  expect(screen.getByText(`SHA ${FULL_RELEASE_SHA}`)).toBeTruthy()

  // New test on original code failed as expected, so its details remain open
  const beforeOut = screen.getByText("TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'", {
    selector: 'pre',
  })
  expect(beforeOut.closest('details')?.open).toBe(true)
  expect(screen.getByText('1 passed in 0.02s').closest('details')?.open).toBe(false)

  // Saved proven draft never exposes generation, approval, or PR creation controls
  expect(screen.queryByRole('button', { name: 'Draft a fix' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Reject' })).toBeNull()
  expect(screen.queryByRole('button', { name: /pull request/i })).toBeNull()
  expect(post).not.toHaveBeenCalled()
})
