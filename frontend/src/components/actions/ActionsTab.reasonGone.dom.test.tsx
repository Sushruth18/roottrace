// An action whose reason is gone (backend/app/actions/reason.py): the server blocks it, or its worker fails it, with a
// sentence in result.reason. The card says that sentence, that this is final, and where a new action comes from. While
// the server says an action is not allowed any more (still_allowed), nothing that takes it further is offered; when
// that changes between reading and clicking, the server's answer is shown.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ActionsTab } from '@/components/actions/ActionsTab'
import { approveAction, dryRunAction, executeAction, getIncident, getInvestigation, listActions, listInvestigations } from '@/lib/api'
import { ApiError } from '@/lib/apiError'
import { s7IncidentId, s7IncidentSummary, s7Investigation, s7InvestigationSummary } from '@/mocks/s7'
import { APPROVAL, makeAction } from '@/test/actionFixtures'
import type { ActionRecord, HypothesisView, IncidentStatus, InvestigationSummary } from '@/types/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  approveAction: vi.fn(),
  dryRunAction: vi.fn(),
  executeAction: vi.fn(),
  getIncident: vi.fn(),
  getInvestigation: vi.fn(),
  listActions: vi.fn(),
  listInvestigations: vi.fn(),
}))

const REJECTED = 'The cause was rejected, so this action can no longer run.'
const gone = (reason = REJECTED) => ({ outcome: 'refused', code: 'action_reason_gone', reason })
const NO_WHY = /did not record why|Blocked when it was proposed/
const rank1 = s7Investigation.hypotheses.find((h) => h.rank === 1)!
const ofRun = (over: Partial<ActionRecord>) =>
  makeAction({ hypothesis_id: rank1.id, investigation_id: s7Investigation.id, ...over })

let server: ActionRecord[]
let client: QueryClient
beforeEach(() => {
  vi.mocked(approveAction).mockReset()
  vi.mocked(executeAction).mockReset()
  vi.mocked(listActions).mockImplementation(async () => server)
})

function setup(
  action: Partial<ActionRecord>,
  {
    hypothesis = {},
    status = 'diagnosed',
    runs = [s7InvestigationSummary],
    runInProgress = false,
  }: { hypothesis?: Partial<HypothesisView>; status?: IncidentStatus; runs?: InvestigationSummary[]; runInProgress?: boolean } = {},
) {
  server = [ofRun(action)]
  vi.mocked(getIncident).mockResolvedValue({
    incident: { ...s7IncidentSummary, status },
    alerts: [],
    latest_investigation: runs[0],
  })
  vi.mocked(getInvestigation).mockImplementation(async (id) => ({
    ...s7Investigation,
    id,
    hypotheses: s7Investigation.hypotheses.map((h) =>
      id !== s7Investigation.id ? { ...h, id: `${id}-${h.rank}` } : h.rank === 1 ? { ...h, ...hypothesis } : h,
    ),
  }))
  vi.mocked(listInvestigations).mockResolvedValue(runs)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  render(
    <QueryClientProvider client={client}>
      <ActionsTab incidentId={s7IncidentId} runInProgress={runInProgress} />
    </QueryClientProvider>,
  )
  return userEvent.setup()
}
const card = () => screen.findByRole('article')

describe('a blocked action', () => {
  it.each([
    ['without an approval', null],
    ['after an approval', APPROVAL],
  ])("shows the server's reason once, %s", async (_name, latest_approval) => {
    setup({ status: 'blocked', result: gone(), latest_approval })
    const text = (await card()).textContent!
    expect(text.split(REJECTED)).toHaveLength(2)
    expect(text).toContain('Blocked by the server')
    expect(text).not.toMatch(NO_WHY)
    expect(text).not.toContain('action_reason_gone')
  })

  it("keeps the earlier approval on record, and does not mistake its reason for the block's", async () => {
    setup({ status: 'blocked', result: gone(), latest_approval: APPROVAL })
    const record = await screen.findByRole('region', { name: 'Decision' })
    expect(record.textContent).toContain('Approved at 13 Dec 2026, 19:14:43 IST')
    expect(record.textContent).toContain(`Reason for approving: ${APPROVAL.reason}`)
  })

  it('says why it is not known only for an old record without a reason', async () => {
    setup({ status: 'blocked', result: null, dry_run_diff: null })
    const record = await screen.findByRole('region', { name: 'Decision' })
    expect(record.textContent).toContain('Blocked when it was proposed')
    expect(record.textContent).toContain('the backend did not record why')
  })

  it.each([
    ['the server', { result: gone() }],
    ['a person', { latest_approval: { ...APPROVAL, decision: 'block' as const, reason: 'Wrong service.' } }],
  ])('is final, blocked by %s: a new investigation has to suggest a new action, and Re-run is there', async (_name, over) => {
    setup({ status: 'blocked', ...over })
    const article = await card()
    expect(article.textContent).toMatch(/This is final\. A new investigation has to suggest a new action/)
    expect(article.textContent).toMatch(/Re-run investigation at the top of the page/)
    expect(within(article).queryByRole('button', { name: /dry-run$|^Approve|^Execute|^Block|^Cancel/ })).toBeNull()
  })

  it('does not send anyone to Re-run while a run is in progress', async () => {
    setup({ status: 'blocked', result: gone() }, { runInProgress: true })
    const text = (await card()).textContent!
    expect(text).toMatch(/A new investigation has to suggest a new action\. One is running now\./)
    expect(text).not.toMatch(/choose Re-run/i)
  })
})

describe('a failed action whose reason went away before the change was sent', () => {
  it("shows the server's sentence without its code, and that nothing was changed", async () => {
    setup({ status: 'failed', result: gone(), latest_approval: APPROVAL })
    const band = await screen.findByRole('region', { name: 'Outcome' })
    expect(within(band).getByText(REJECTED)).toBeTruthy()
    expect(band.textContent).not.toContain('action_reason_gone')
    expect(band.textContent).toContain('Nothing was changed in the cluster.')
    expect(band.textContent).toContain('choose Re-run investigation')
  })

  it('does not send anyone to Re-run while a run is in progress', async () => {
    setup({ status: 'failed', result: gone(), latest_approval: APPROVAL }, { runInProgress: true })
    const band = await screen.findByRole('region', { name: 'Outcome' })
    expect(band.textContent).toContain('wait for the investigation that is running')
    expect(band.textContent).not.toContain('choose Re-run')
  })
})

const LATER = '2099-01-01T00:00:00Z'
const STEPS: [string, Partial<ActionRecord>, RegExp][] = [
  ['proposed', { status: 'proposed', dry_run_diff: null, action_hash: null }, /^Request dry-run$/],
  ['dry-run done', { status: 'dry_run_done' }, /^Approve/],
  ['approved', { status: 'approved', latest_approval: { ...APPROVAL, expires_at: LATER } }, /^Execute/],
]
const FORWARD = /^Request dry-run$|^Approve|^Execute/

describe('an action the server does not allow any more', () => {
  const NO = { still_allowed: false, not_allowed_reason: 'A person confirmed another cause, so this action can no longer run.' }

  it.each(STEPS)('%s: nothing that takes it further, and why, once', async (_name, action) => {
    setup({ ...action, ...NO })
    const article = await card()
    expect(within(article).getAllByText(NO.not_allowed_reason)).toHaveLength(1)
    expect(within(article).queryByRole('button', { name: FORWARD })).toBeNull()
    // The rest of the card must not ask for the next step either.
    expect(article.textContent).not.toMatch(/Waiting for|until a person approves it|needs a dry-run first|Nothing is applied/)
    expect(within(article).getByRole('button', { name: 'Cancel action' })).toBeTruthy()
  })

  it('does not take focus when the page opens on it', async () => {
    setup({ status: 'dry_run_done', ...NO })
    await screen.findByText(NO.not_allowed_reason)
    expect(document.activeElement).toBe(document.body)
  })

  it('says it once when the dry-run found it, without the code', async () => {
    const reason = 'An earlier rollback already removed the version of payment that this action would bring back, so it cannot run.'
    setup({ status: 'proposed', action_hash: null, dry_run_diff: { refused: 'version_already_removed', reason }, still_allowed: false, not_allowed_reason: reason })
    const text = (await card()).textContent!
    expect(text.split(reason)).toHaveLength(2)
    expect(text).not.toContain('version_already_removed')
  })

  it('gives the reason also when the approval has run out', async () => {
    setup({ status: 'approved', latest_approval: APPROVAL, ...NO })
    const article = await card()
    expect(within(article).getByText(NO.not_allowed_reason)).toBeTruthy()
    expect(within(article).getByRole('region', { name: 'Approval expired' })).toBeTruthy()
  })
})

describe('the server decides, not the page', () => {
  const NEWER = { ...s7InvestigationSummary, id: 'INV-0002', finished_at: '2026-11-30T11:00:00Z' }
  // Everything the page itself once held an action for.
  const LOOKS_GONE: Parameters<typeof setup>[1] = { hypothesis: { status: 'human_rejected' }, runs: [NEWER, s7InvestigationSummary], status: 'resolved' }

  it.each(STEPS)('%s: allowed by the server, it is offered whatever the page has read elsewhere', async (_name, action, button) => {
    setup({ ...action, still_allowed: true, not_allowed_reason: null, newer_run_note: null }, LOOKS_GONE)
    expect(await screen.findByRole('button', { name: button })).toBeTruthy()
  })

  it.each(STEPS)('%s: an older backend without the fields, it is offered as before', async (_name, action, button) => {
    setup(action, LOOKS_GONE)
    expect(await screen.findByRole('button', { name: button })).toBeTruthy()
  })
})

describe("the server's note about a newer run", () => {
  const NOTE = 'A newer investigation ended without a supported answer.'

  it.each(STEPS)('%s: is shown, and the next step stays', async (_name, action, button) => {
    setup({ ...action, still_allowed: true, not_allowed_reason: null, newer_run_note: NOTE })
    const article = await card()
    const note = within(article).getByText(NOTE)
    expect(note.closest('[role="alert"]')).toBeNull()
    expect(within(article).getByRole('button', { name: button })).toBeTruthy()
  })
})

describe('when it changes between reading and clicking', () => {
  async function submitApproval(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(/target name/i), 'payment')
    await user.type(within(dialog).getByLabelText(/reason/i), 'Go.')
    await user.click(within(dialog).getByRole('button', { name: 'Approve rollback' }))
    return dialog
  }

  it("a refused approval says the server's sentence, asks for nothing more, and leaves the card blocked", async () => {
    const user = setup({ status: 'dry_run_done' })
    vi.mocked(approveAction).mockImplementation(async () => {
      server = [ofRun({ status: 'blocked', result: gone() })]
      throw new ApiError(409, REJECTED, 'action_reason_gone')
    })
    const dialog = await submitApproval(user)
    expect((await within(dialog).findByRole('alert')).textContent).toBe(REJECTED)
    expect(within(dialog).getByRole('heading', { name: 'Not approved' })).toBeTruthy()
    expect(dialog.textContent).toMatch(/This is final\. A new investigation has to suggest a new action/)
    expect(dialog.textContent).not.toMatch(/still needed|Get a dry-run|starts it straight away/i)
    expect(within(dialog).queryByRole('button', { name: /approve/i })).toBeNull()
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true))

    await user.click(within(dialog).getAllByRole('button', { name: 'Close' })[0])
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect((await card()).textContent).toContain(REJECTED)
    expect(screen.queryByRole('button', { name: /^Approve/ })).toBeNull()
    expect((await card()).contains(document.activeElement)).toBe(true)
    expect(approveAction).toHaveBeenCalledTimes(1)
  })

  it('does not offer Approve again if the card could not be read again', async () => {
    const user = setup({ status: 'dry_run_done' })
    vi.mocked(approveAction).mockRejectedValue(new ApiError(409, REJECTED, 'action_reason_gone'))
    const dialog = await submitApproval(user)
    await within(dialog).findByRole('alert')
    await user.click(within(dialog).getAllByRole('button', { name: 'Close' })[0])
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(within(await card()).getByText(REJECTED)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^Approve/ })).toBeNull()
  })

  it('a refused start does not offer to start it again', async () => {
    const user = setup({ status: 'approved', latest_approval: { ...APPROVAL, expires_at: '2099-01-01T00:00:00Z' } })
    vi.mocked(executeAction).mockRejectedValue(new ApiError(409, REJECTED, 'action_reason_gone'))
    await user.click(await screen.findByRole('button', { name: 'Execute approved action' }))
    const article = await card()
    expect(await within(article).findByText(REJECTED)).toBeTruthy()
    expect(within(article).queryByRole('button', { name: /Execute/ })).toBeNull()
    expect(article.textContent).not.toMatch(/start it again/)
  })

  it('a refused dry-run reads the action again, and then says why in plain words only', async () => {
    const user = setup({ status: 'proposed', dry_run_diff: null, action_hash: null, still_allowed: true, not_allowed_reason: null })
    vi.mocked(dryRunAction).mockImplementation(async () => {
      server = [ofRun({ status: 'proposed', dry_run_diff: null, action_hash: null, still_allowed: false, not_allowed_reason: REJECTED })]
      throw new ApiError(409, "cannot approve action for hypothesis with status 'human_rejected'", 'policy_denied')
    })
    await user.click(await screen.findByRole('button', { name: 'Request dry-run' }))
    const article = await card()
    expect(await within(article).findByText(REJECTED)).toBeTruthy()
    expect(article.textContent).not.toContain('human_rejected')
    // The button that had focus is gone: focus stays in the card.
    await waitFor(() => expect(article.contains(document.activeElement)).toBe(true))
  })

  it('the open approval form gives way when the server stops allowing the action', async () => {
    const user = setup({ status: 'dry_run_done', still_allowed: true, not_allowed_reason: null })
    await user.click(await screen.findByRole('button', { name: 'Approve rollback' }))
    server = [ofRun({ status: 'dry_run_done', still_allowed: false, not_allowed_reason: REJECTED })]
    await act(() => client.invalidateQueries())
    const dialog = await screen.findByRole('dialog', { name: 'Not approved' })
    expect(within(dialog).getByRole('alert').textContent).toBe(REJECTED)
    await user.click(within(dialog).getAllByRole('button', { name: 'Close' })[0])
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect((await card()).contains(document.activeElement)).toBe(true)
  })
})
