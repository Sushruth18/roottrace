// When a check ends, the mock moves the hypothesis the way backend/executor/verify_job.py _finish does,
// and says so the way the stream does (hypothesis.updated), so the Diagnosis tab reads the new status:
//  - verified: confirmed_by_remediation; anything else: remediation_inconclusive;
//  - only from evidence_verified, human_confirmed or human_corrected;
//  - a verified check of an action whose target is not the hypothesis's service leaves it alone.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { s7Investigation, s7ProposedAction } from '@/mocks/s7'

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

async function freshStore(scenario: string | null) {
  vi.resetModules()
  window.history.replaceState({}, '', `/incidents/INC-0017${scenario ? `?mock=${scenario}` : ''}`)
  return import('@/mocks/store')
}
type Store = Awaited<ReturnType<typeof freshStore>>

async function playToEnd(store: Store) {
  const id = s7ProposedAction.id
  await store.mockDryRunAction(id)
  await vi.advanceTimersByTimeAsync(1000)
  await store.mockApproveAction(id, { typed_target: 'payment', reason: 'Confirmed.' })
  await store.mockExecuteAction(id)
  await vi.advanceTimersByTimeAsync(60_000)
}

const hypothesisOfAction = async (store: Store) => {
  const inv = await store.mockGetInvestigation(s7Investigation.id)
  return inv.hypotheses.find((h) => h.id === s7ProposedAction.hypothesis_id)!
}

function listen(store: Store) {
  const events: { event: string; data: Record<string, unknown> }[] = []
  const stop = store.subscribeMockHypothesisEvents((raw) => events.push(JSON.parse(raw)))
  return { events, stop }
}

describe('the hypothesis when the check ends', () => {
  it('is confirmed by remediation after a verified check, and a hypothesis.updated event says so', async () => {
    const store = await freshStore(null)
    const { events, stop } = listen(store)
    await playToEnd(store)
    stop()
    expect((await hypothesisOfAction(store)).status).toBe('confirmed_by_remediation')
    expect(events).toHaveLength(1)
    expect(events[0]).toMatchObject({
      event: 'hypothesis.updated',
      data: { investigation_id: s7Investigation.id, hypothesis_id: s7ProposedAction.hypothesis_id, status: 'confirmed_by_remediation' },
    })
  })

  it('is remediation inconclusive after a check that did not pass', async () => {
    const store = await freshStore('not_verified')
    const { events, stop } = listen(store)
    await playToEnd(store)
    stop()
    expect((await hypothesisOfAction(store)).status).toBe('remediation_inconclusive')
    expect(events.map((e) => e.data.status)).toEqual(['remediation_inconclusive'])
  })

  it('is left alone, with no event, when a person rejected it first', async () => {
    const store = await freshStore(null)
    await store.mockReviewHypothesis(s7ProposedAction.hypothesis_id!, { verdict: 'reject', note: '' })
    const { events, stop } = listen(store)
    await playToEnd(store).catch(() => undefined)
    stop()
    expect((await hypothesisOfAction(store)).status).toBe('human_rejected')
    expect(events).toEqual([])
  })
})
