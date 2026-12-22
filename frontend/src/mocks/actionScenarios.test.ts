// The mock server's action scenarios for the three ways a start can go wrong after approval:
//   ?mock=lost-execute      the server takes the start, the answer is lost, and reads fail for a while;
//   ?mock=expired-approval  the approval runs out a few seconds after it is given;
//   ?mock=silent-verify     the action is executed and verification never reports.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { s7ProposedAction } from '@/mocks/s7'

async function freshStore(search: string) {
  vi.resetModules()
  window.history.replaceState({}, '', `/incidents/INC-0017${search}`)
  return import('@/mocks/store')
}

/** proposed -> dry_run_done -> approved, the way the page gets there. */
async function approve(store: Awaited<ReturnType<typeof freshStore>>) {
  await store.mockDryRunAction(s7ProposedAction.id)
  await vi.advanceTimersByTimeAsync(1000)
  return store.mockApproveAction(s7ProposedAction.id, { typed_target: 'payment', reason: 'Confirmed.' })
}

const statusOf = async (store: Awaited<ReturnType<typeof freshStore>>) =>
  (await store.mockListActions(s7ProposedAction.incident_id))[0].status

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

describe('?mock=lost-execute', () => {
  it('fails the read an action event triggers during the start, as that event is lost too', async () => {
    const store = await freshStore('?mock=lost-execute')
    await approve(store)
    const reads: Promise<unknown>[] = []
    const stop = store.subscribeMockActionEvents(() => {
      reads.push(store.mockListActions(s7ProposedAction.incident_id).then(() => 'answered', () => 'failed'))
    })
    await store.mockExecuteAction(s7ProposedAction.id).catch(() => undefined)
    stop()
    expect(reads.length).toBeGreaterThan(0)
    expect(await Promise.all(reads)).toEqual(reads.map(() => 'failed'))
  })

  it('starts the action, then answers with a network error instead of the result', async () => {
    const store = await freshStore('?mock=lost-execute')
    await approve(store)
    const err = await store.mockExecuteAction(s7ProposedAction.id).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(TypeError)
    expect((err as Error).name).not.toBe('ApiError')

    // Reads fail for a while, as the network is still down…
    await expect(store.mockListActions(s7ProposedAction.incident_id)).rejects.toBeInstanceOf(TypeError)
    // …then answer, and say the server did take the start.
    await vi.advanceTimersByTimeAsync(store.LOST_NETWORK_MS)
    expect(await statusOf(store)).not.toBe('approved')
  })
})

describe('?mock=expired-approval', () => {
  it('gives an approval that runs out soon, and refuses to start until then without spending it', async () => {
    const store = await freshStore('?mock=expired-approval')
    const approved = await approve(store)
    const expiresAt = Date.parse(approved.latest_approval!.expires_at!)
    expect(expiresAt - Date.now()).toBe(store.EXPIRING_APPROVAL_MS)

    const early = await store.mockExecuteAction(s7ProposedAction.id).catch((e: unknown) => e)
    expect((early as { name: string }).name).toBe('ApiError')
    expect((early as { code: string }).code).not.toMatch(/approval_token/)
    expect(await statusOf(store)).toBe('approved')
  })

  it('answers approval_token_expired once expires_at has passed', async () => {
    const store = await freshStore('?mock=expired-approval')
    await approve(store)
    await vi.advanceTimersByTimeAsync(store.EXPIRING_APPROVAL_MS)
    const late = await store.mockExecuteAction(s7ProposedAction.id).catch((e: unknown) => e)
    expect((late as { status: number }).status).toBe(409)
    expect((late as { code: string }).code).toBe('approval_token_expired')
    expect(await statusOf(store)).toBe('approved')
  })
})

describe('?mock=silent-verify', () => {
  it('executes the action and then never writes a verification record', async () => {
    const store = await freshStore('?mock=silent-verify')
    await approve(store)
    await store.mockExecuteAction(s7ProposedAction.id)
    await vi.advanceTimersByTimeAsync(10 * 60_000)
    const [action] = await store.mockListActions(s7ProposedAction.incident_id)
    expect(action.status).toBe('executed')
    expect(action.executed_at).toBeTruthy()
    expect(action.verification ?? null).toBeNull()
    expect(action.verified_at ?? null).toBeNull()
  })
})
