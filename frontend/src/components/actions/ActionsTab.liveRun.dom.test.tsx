// What INC-0019, the first live run, showed on the action card, item by item. The API module is mocked,
// so these tests send no request anywhere.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { approveAction, executeAction, getIncident, getInvestigation, listActions } from '@/lib/api'
import { queryKeys } from '@/lib/queries'
import { s7IncidentId } from '@/mocks/s7'
import { APPROVAL, EXECUTED, makeAction, verification } from '@/test/actionFixtures'
import { incidentOf } from '@/test/inboxFixtures'
import { SK, liveInvestigation } from '@/test/liveTimeline'
import type { ActionRecord, Alert, IncidentDetail, Investigation } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listActions: vi.fn(),
  approveAction: vi.fn(),
  executeAction: vi.fn(),
  getIncident: vi.fn(),
  getInvestigation: vi.fn(),
}))

const alertAt = (id: string, at: string): Alert => ({
  id,
  incident_id: s7IncidentId,
  name: 'HighErrorRate',
  service: 'payment',
  severity: 'critical',
  status: 'resolved',
  started_at: at,
  received_at: at,
  ends_at: null,
  summary: '',
})

// INC-0019's moments: first alert 15:30:38, approved 15:34:54, verified 15:38:26.
const FIRST_ALERT = '2026-12-23T15:30:38Z'
const APPROVED_AT = '2026-12-23T15:34:54Z'
const VERIFIED_AT = '2026-12-23T15:38:26Z'

let server: ActionRecord[]
let alerts: Alert[]
// The latest run, with rank 1 reviewed by SK (dev): the one place the API names a person.
const investigation = { ...liveInvestigation, id: 'inv-1' } as unknown as Investigation

function setup(initial: ActionRecord[], run: Investigation = investigation) {
  server = initial
  vi.mocked(listActions).mockImplementation(async () => server)
  vi.mocked(getIncident).mockImplementation(
    async (): Promise<IncidentDetail> => ({
      incident: incidentOf(s7IncidentId, 'mitigating', FIRST_ALERT),
      alerts,
      latest_investigation: { id: 'inv-1', status: 'done' } as IncidentDetail['latest_investigation'],
    }),
  )
  vi.mocked(getInvestigation).mockResolvedValue(run)
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} />
    </QueryClientProvider>,
  )
  return client
}

const approval = { ...APPROVAL, user_id: SK.id, created_at: APPROVED_AT, expires_at: '2099-01-01T00:00:00Z' }
const progress = () => screen.getByRole('region', { name: 'Execution progress' })

/** matchMedia for prefers-reduced-motion; jsdom has none. */
function prefersReducedMotion(reduce: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: reduce && query.includes('reduce'),
    media: query,
    addEventListener() {},
    removeEventListener() {},
  })) as unknown as typeof window.matchMedia
}

beforeEach(() => {
  alerts = [alertAt('a2', '2026-12-23T15:31:22Z'), alertAt('a1', FIRST_ALERT)]
  vi.mocked(approveAction).mockReset()
  vi.mocked(executeAction).mockReset()
  prefersReducedMotion(false)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('who decided (item 4)', () => {
  it('names the approver from their review, never by an ID', async () => {
    setup([makeAction({ status: 'approved', latest_approval: approval })])
    const record = await screen.findByRole('region', { name: 'Decision' })
    await waitFor(() => expect(record.textContent).toContain('Approved by SK (dev)'))
    expect(record.textContent).not.toContain('d3c3b75b')
    expect(record.textContent).not.toMatch(/\buser\b/)
  })

  it('says when, not who, when no name is known', async () => {
    setup([makeAction({ status: 'approved', latest_approval: { ...approval, user_id: '0f0f0f0f-aaaa-bbbb-cccc-111122223333' } })])
    const record = await screen.findByRole('region', { name: 'Decision' })
    await waitFor(() => expect(getInvestigation).toHaveBeenCalled())
    expect(record.textContent).toContain('Approved at 23 Dec 2026, 21:04:54 IST')
    expect(record.textContent).not.toMatch(/ by /)
    expect(record.textContent).not.toContain('0f0f0f0f')
  })
})

describe('verifying after recovery (item 3)', () => {
  const verifying = (over: Parameters<typeof verification>[0]) =>
    makeAction({ status: 'executed', ...EXECUTED, latest_approval: approval, verification: verification(over) })
  const lastFailed = [{ kind: 'breach', text: 'payment alert firing: ProbeFailing', value: null, metric: 'alerts', service: 'payment' }]

  it('does not show the last failed check as still blocking once healthy_since is set', async () => {
    setup([verifying({ healthy_since: '2026-12-13T13:49:00Z', blockers: lastFailed })])
    await screen.findByRole('region', { name: 'Execution progress' })
    expect(progress().textContent).not.toMatch(/still blocking/i)
    expect(progress().textContent).not.toContain('ProbeFailing')
  })

  it('still shows them while the services are not healthy', async () => {
    setup([verifying({ healthy_since: null, blockers: lastFailed })])
    await screen.findByRole('region', { name: 'Execution progress' })
    expect(progress().textContent).toMatch(/still blocking/i)
    expect(progress().textContent).toContain('payment alert firing: ProbeFailing')
  })
})

describe('while executing (item 5)', () => {
  it('says what the executor is doing and how long it has been since approval', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date(Date.parse(APPROVED_AT) + 42_000))
    setup([makeAction({ status: 'executing', latest_approval: approval })])
    await screen.findByRole('region', { name: 'Execution progress' })
    const status = within(progress()).getByRole('status')
    expect(status.textContent).toMatch(/executing/i)
    expect(status.textContent).toContain('Rolling payment back to revision 27')
    const timer = within(progress()).getByRole('timer')
    expect(progress().textContent).toMatch(/since approval/i)
    expect(timer.textContent).toBe('0:42')
    const before = status.textContent

    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(timer.textContent).toBe('0:47')
    // The live region says what is happening; it does not tick.
    expect(status.textContent).toBe(before)
  })
})

describe('after approval (item 6)', () => {
  async function approveIt(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/target name/i), 'payment')
    await user.type(within(dialog).getByLabelText(/reason/i), 'Regression in 1.5.0')
    await user.click(within(dialog).getByRole('button', { name: 'Approve rollback' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  }

  function serverApproves() {
    vi.mocked(approveAction).mockImplementation(async () => {
      server = [makeAction({ status: 'approved', latest_approval: approval })]
      return server[0]
    })
    vi.mocked(executeAction).mockImplementation(async () => {
      server = [makeAction({ status: 'executing', latest_approval: approval })]
      return server[0]
    })
  }

  it('brings the progress into view once, smoothly, below the sticky header', async () => {
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    serverApproves()
    const client = setup([makeAction()])
    const user = userEvent.setup()
    await approveIt(user)

    await waitFor(() => expect(scrolled).toHaveBeenCalledTimes(1))
    expect(scrolled.mock.contexts[0]).toBe(progress())
    // block: start lines it up with the page's scroll padding, which is the header's height.
    expect(scrolled.mock.calls[0][0]).toEqual({ block: 'start', behavior: 'smooth' })

    // Later steps do not scroll again.
    server = [makeAction({ status: 'executed', ...EXECUTED, latest_approval: approval, verification: verification() })]
    await act(() => client.refetchQueries({ queryKey: queryKeys.actions(s7IncidentId) }))
    await waitFor(() => expect(within(progress()).getByRole('status').textContent).toMatch(/verifying/i))
    expect(scrolled).toHaveBeenCalledTimes(1)
  })

  it('jumps instead of gliding under reduced motion', async () => {
    prefersReducedMotion(true)
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    serverApproves()
    setup([makeAction()])
    await approveIt(userEvent.setup())
    await waitFor(() => expect(scrolled).toHaveBeenCalledTimes(1))
    expect(scrolled.mock.calls[0][0]).toEqual({ block: 'start', behavior: 'instant' })
  })

  it('does not scroll if the person scrolled away before the progress showed', async () => {
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    // The server took the approval, but every read so far still says dry-run done.
    vi.mocked(approveAction).mockResolvedValue(makeAction({ status: 'approved', latest_approval: approval }))
    vi.mocked(executeAction).mockResolvedValue(makeAction({ status: 'executing', latest_approval: approval }))
    const client = setup([makeAction()])
    await approveIt(userEvent.setup())
    expect(screen.queryByRole('region', { name: 'Execution progress' })).toBeNull()

    window.dispatchEvent(new WheelEvent('wheel', { deltaY: 200 }))
    server = [makeAction({ status: 'executing', latest_approval: approval })]
    await act(() => client.refetchQueries({ queryKey: queryKeys.actions(s7IncidentId) }))
    await screen.findByRole('region', { name: 'Execution progress' })
    expect(scrolled).not.toHaveBeenCalled()
  })
})

describe('the end (item 7)', () => {
  const verified = (over: Partial<ActionRecord> = {}) =>
    makeAction({
      status: 'verified',
      ...EXECUTED,
      result: { ...EXECUTED.result, from_revision: 30, to_revision: 29, new_revision: 31 },
      latest_approval: approval,
      verified_at: VERIFIED_AT,
      verification: verification({
        outcome: 'verified',
        finished_at: VERIFIED_AT,
        healthy_since: '2026-12-23T15:37:54Z',
        reason: 'payment, order, gateway healthy for 30 s',
        samples: ['payment', 'order', 'gateway'].map((service) => ({
          at: '2026-12-23T15:38:26Z',
          service,
          err_ratio: 0,
          p95_s: 0.08,
          alerts: [],
        })),
      }),
      ...over,
    })

  it('gives no time from the first alert on a replay: its alerts are from the captured bundle', async () => {
    setup([verified()], { ...investigation, mode: 'bundle' })
    const finished = await screen.findByRole('region', { name: 'Finished' })
    await screen.findByText('Approved by SK (dev)', { exact: false })
    expect(finished.textContent).not.toMatch(/from the first alert/)
  })

  it('puts a finished message at the top of the card', async () => {
    setup([verified()])
    const finished = await screen.findByRole('region', { name: 'Finished' })
    const text = finished.textContent ?? ''
    expect(text).toContain('Rolled back payment from revision 30 to 29')
    expect(text).toContain('shoplite:payment-1.5.0')
    expect(text).toContain('shoplite:payment-1.4.0')
    expect(text).toContain('The services recovered: payment, order and gateway stayed healthy for 30 s.')
    await waitFor(() => expect(finished.textContent).toContain('7 min 48 s from the first alert to verified.'))
    expect(text).toMatch(/closes by itself about 10 minutes after its alerts stop/)
    expect(text).toContain('that shows recovery, not that the action is why')
    expect(text).not.toMatch(/resolved/i)

    // At the top: before the rationale, the progress and the decision.
    const card = screen.getByRole('article')
    const first = (el: Element) => finished.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING
    expect(first(within(card).getByText('Rationale'))).toBeTruthy()
    expect(first(progress())).toBeTruthy()
    expect(first(screen.getByRole('region', { name: 'Decision' }))).toBeTruthy()
    // Said once: no second outcome block lower down.
    expect(screen.queryByRole('region', { name: 'Outcome' })).toBeNull()
  })

  it('leaves the total time out when a moment is missing', async () => {
    alerts = []
    setup([verified()])
    const finished = await screen.findByRole('region', { name: 'Finished' })
    await waitFor(() => expect(getIncident).toHaveBeenCalled())
    await act(() => Promise.resolve())
    expect(finished.textContent).not.toMatch(/first alert/)
  })
})
