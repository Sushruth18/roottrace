// The mock server refuses an action whose reason is gone as the backend does (backend/app/actions/reason.py): 409
// action_reason_gone, and the action is blocked with the sentence in its result. And the ?mock= states to see it.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { s7IncidentId, s7Investigation, s7ProposedAction } from '@/mocks/s7'

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

async function freshStore(scenario?: string) {
  vi.resetModules()
  window.history.replaceState({}, '', `/incidents/${s7IncidentId}${scenario ? `?mock=${scenario}` : ''}`)
  return import('@/mocks/store')
}
type Store = Awaited<ReturnType<typeof freshStore>>

const ID = s7ProposedAction.id
const first = async (store: Store) => (await store.mockListActions(s7IncidentId)).find((a) => a.id === ID)!
const approve = (store: Store) => store.mockApproveAction(ID, { typed_target: 'payment', reason: 'Go.' })
const failure = (promise: Promise<unknown>) => promise.then(() => null, (e: unknown) => e)
const GONE = { status: 409, code: 'action_reason_gone' }
const review = (store: Store, over: object) =>
  store.mockReviewHypothesis(s7ProposedAction.hypothesis_id!, { note: 'x', ...over } as Parameters<Store['mockReviewHypothesis']>[1])

async function dryRun(store: Store) {
  await store.mockDryRunAction(ID)
  await vi.advanceTimersByTimeAsync(1000)
}

describe('the refusal', () => {
  it.each([
    ['a rejected cause', { verdict: 'reject' }, /^The cause was rejected, /],
    ['another service', { verdict: 'correct', corrected_service: 'order', corrected_category: 'deployment_regression' }, /^The cause was corrected to something else, /],
    ['another category', { verdict: 'correct', corrected_service: 'payment', corrected_category: 'config_error' }, /^The cause was corrected to something else, /],
  ])('blocks the action on approve after %s', async (_name, verdict, message) => {
    const store = await freshStore()
    await dryRun(store)
    await review(store, verdict)
    const err = await failure(approve(store))
    expect(err).toMatchObject({ ...GONE, message: expect.stringMatching(message) })
    expect(await first(store)).toMatchObject({
      status: 'blocked',
      result: { outcome: 'refused', code: 'action_reason_gone', reason: (err as Error).message },
    })
    const [entry] = await store.mockListAuditLog({ limit: 1 })
    expect(entry).toMatchObject({ actor: 'system', event: 'action.blocked', payload: { attempted: 'approve' } })
    expect(await store.mockVerifyAuditChain()).toMatchObject({ valid: true })
  })

  it('blocks it on execute too, and keeps the approval', async () => {
    const store = await freshStore()
    await dryRun(store)
    await approve(store)
    await review(store, { verdict: 'reject' })
    expect(await failure(store.mockExecuteAction(ID))).toMatchObject(GONE)
    expect(await first(store)).toMatchObject({ status: 'blocked', latest_approval: { decision: 'approve' } })
  })

  it('a re-run with the same cause keeps the older action, and suggests one of its own', async () => {
    const store = await freshStore()
    await dryRun(store)
    await store.mockRerunInvestigation(s7IncidentId)
    const actions = await store.mockListActions(s7IncidentId)
    const next = actions.find((a) => a.id !== ID)!
    expect(next).toMatchObject({ status: 'proposed', target: 'payment', dry_run_diff: null, still_allowed: true })
    expect(await first(store)).toMatchObject({ status: 'dry_run_done', still_allowed: true, not_allowed_reason: null, newer_run_note: null })
    expect((await approve(store)).status).toBe('approved')
    const latest = (await store.mockGetIncident(s7IncidentId)).latest_investigation!
    expect(next.investigation_id).toBe(latest.id)
    const answer = await store.mockGetInvestigation(latest.id)
    expect(answer.hypotheses.map((h) => h.id)).toContain(next.hypothesis_id)
    expect(answer.hypotheses.map((h) => h.id)).not.toContain(s7ProposedAction.hypothesis_id)
  })

  it('a dry-run that would bring back a version an earlier rollback removed is refused, with the reason stored', async () => {
    const store = await freshStore()
    await dryRun(store)
    await approve(store)
    await store.mockExecuteAction(ID)
    await vi.advanceTimersByTimeAsync(60_000)
    await store.mockRerunInvestigation(s7IncidentId)
    const next = (await store.mockListActions(s7IncidentId)).find((a) => a.id !== ID)!
    await store.mockDryRunAction(next.id)
    await vi.advanceTimersByTimeAsync(1000)
    const after = (await store.mockListActions(s7IncidentId)).find((a) => a.id === next.id)!
    expect(after).toMatchObject({ status: 'proposed', still_allowed: false, dry_run_diff: { refused: 'version_already_removed' } })
    expect(after.not_allowed_reason).toMatch(/already removed the version of payment/)
  })

  it('a re-run starts from the answer as the model gave it, not from what a person decided about the last one', async () => {
    const store = await freshStore()
    await review(store, { verdict: 'reject' })
    await store.mockRerunInvestigation(s7IncidentId)
    const latest = (await store.mockGetIncident(s7IncidentId)).latest_investigation!
    const rank1 = (await store.mockGetInvestigation(latest.id)).hypotheses[0]
    expect(rank1).toMatchObject({ status: 'evidence_verified', review: null, allowed_verdicts: ['confirm', 'correct', 'reject'] })
  })
})

describe('the states in the address', () => {
  it.each([
    ['blocked-reason', 'blocked', false, /rejected/],
    ['blocked-approved', 'blocked', true, /corrected/],
    ['failed-reason', 'failed', true, /rejected/],
  ])('?mock=%s opens on a %s action with a reason', async (scenario, status, approved, reason) => {
    const action = await first(await freshStore(scenario))
    expect(action.status).toBe(status)
    expect(action.latest_approval?.decision === 'approve').toBe(approved)
    expect(action.result).toMatchObject({ code: 'action_reason_gone', reason: expect.stringMatching(reason) })
  })

  it('?mock=blocked-old has no reason', async () => {
    expect(await first(await freshStore('blocked-old'))).toMatchObject({ status: 'blocked', result: null, latest_approval: null })
  })

  it.each([
    ['held-rejected', /rejected/],
    ['held-service', /corrected/],
    ['held-category', /corrected/],
    ['held-unsupported', /does not support/],
    ['held-newer', /newer investigation found a different cause/],
    ['held-no-fault', /newer investigation found no clear fault/],
    ['held-confirmed', /confirmed another cause/],
    ['held-resolved', /is resolved/],
    ['gone-on-approve', /rejected/],
  ])('?mock=%s opens on a dry-run that is done, and the server refuses its approval', async (scenario, message) => {
    const store = await freshStore(scenario)
    const before = await first(store)
    expect(before.status).toBe('dry_run_done')
    const err = await failure(approve(store))
    expect(err).toMatchObject({ ...GONE, message: expect.stringMatching(message) })
    // What the action said before the request is what the refusal says, unless it changed in between.
    const known = scenario !== 'gone-on-approve'
    expect(before).toMatchObject({ still_allowed: !known, not_allowed_reason: known ? (err as Error).message : null })
  })

  it('?mock=held-approved is approved, and may not start any more', async () => {
    const store = await freshStore('held-approved')
    expect(await first(store)).toMatchObject({ status: 'approved', still_allowed: false, not_allowed_reason: expect.stringMatching(/rejected/) })
    expect(await failure(store.mockExecuteAction(ID))).toMatchObject(GONE)
  })

  it('?mock=held-version stands at a dry-run that was refused', async () => {
    const store = await freshStore('held-version')
    expect(await first(store)).toMatchObject({ status: 'proposed', still_allowed: false, not_allowed_reason: expect.stringMatching(/already removed/) })
    expect(await store.mockListActions(s7IncidentId)).toHaveLength(1)
  })

  it('?mock=newer-note has a note, and can be approved', async () => {
    const store = await freshStore('newer-note')
    expect(await first(store)).toMatchObject({
      status: 'dry_run_done',
      still_allowed: true,
      newer_run_note: 'A newer investigation ended without a supported answer.',
    })
    expect((await approve(store)).status).toBe('approved')
  })

  it('?mock=gone-on-approve shows nothing of it before the approval', async () => {
    const store = await freshStore('gone-on-approve')
    expect((await store.mockGetInvestigation(s7Investigation.id)).hypotheses[0].status).toBe('evidence_verified')
  })

  it('?mock=gone-on-execute takes the approval and refuses the start', async () => {
    const store = await freshStore('gone-on-execute')
    expect((await approve(store)).status).toBe('approved')
    expect(await failure(store.mockExecuteAction(ID))).toMatchObject(GONE)
  })

  it.each([
    ['answer-unsupported', 'deployment_regression'],
    ['answer-unknown', 'unknown'],
  ])('?mock=%s: an unsupported answer without an action, to correct or reject', async (scenario, category) => {
    const store = await freshStore(scenario)
    const rank1 = (await store.mockGetInvestigation(s7Investigation.id)).hypotheses[0]
    expect(rank1).toMatchObject({ status: 'unsupported', fault_category: category, allowed_verdicts: ['correct', 'reject'] })
    expect(await store.mockListActions(s7IncidentId)).toEqual([])
  })
})
