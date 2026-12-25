// After a person rejects the hypothesis an action was proposed for, the backend refuses its dry-run
// (backend/app/actions/policy.py: 409 policy_denied, rule hypothesis_status_denied) and its approval
// (backend/app/actions/reason.py: 409 action_reason_gone, checked first). Rejecting does not change the action's own
// status. The mock store does the same.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ApiError } from '@/lib/apiError'
import { s7ProposedAction } from '@/mocks/s7'

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

async function freshStore() {
  vi.resetModules()
  window.history.replaceState({}, '', '/incidents/INC-0017')
  return import('@/mocks/store')
}
type Store = Awaited<ReturnType<typeof freshStore>>

const reject = (store: Store) =>
  store.mockReviewHypothesis(s7ProposedAction.hypothesis_id!, { verdict: 'reject', note: 'Catalog was quiet.' })

async function refusal(promise: Promise<unknown>): Promise<ApiError> {
  const err = await promise.then(
    () => null,
    (e: unknown) => e,
  )
  // vi.resetModules gives the store its own copy of ApiError, so the class is not compared.
  expect(err).toMatchObject({ name: expect.any(String), status: expect.any(Number) })
  return err as ApiError
}

describe('an action whose hypothesis was rejected', () => {
  it('gets no dry-run', async () => {
    const store = await freshStore()
    await reject(store)
    const err = await refusal(store.mockDryRunAction(s7ProposedAction.id))
    expect(err.status).toBe(409)
    expect(err.code).toBe('policy_denied')
    expect(err.message).toContain('human_rejected')
  })

  it('gets no approval, even with a dry-run from before the rejection', async () => {
    const store = await freshStore()
    await store.mockDryRunAction(s7ProposedAction.id)
    await vi.advanceTimersByTimeAsync(1000)
    await reject(store)
    const err = await refusal(store.mockApproveAction(s7ProposedAction.id, { typed_target: 'payment', reason: 'Go.' }))
    expect(err.code).toBe('action_reason_gone')
  })

  it('keeps its own status: rejecting a hypothesis does not block the action', async () => {
    const store = await freshStore()
    await reject(store)
    const [action] = await store.mockListActions(s7ProposedAction.incident_id)
    expect(action.status).toBe('proposed')
  })

  it('is refused when a correction names another service than its target', async () => {
    const store = await freshStore()
    await store.mockReviewHypothesis(s7ProposedAction.hypothesis_id!, {
      verdict: 'correct',
      corrected_service: 'order',
      corrected_category: 'deployment_regression',
      note: 'It was order.',
    })
    const err = await refusal(store.mockDryRunAction(s7ProposedAction.id))
    expect(err.code).toBe('policy_denied')
  })
})
