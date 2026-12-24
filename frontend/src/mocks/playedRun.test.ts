// A scripted run (?mock=run and friends) plays out now. Everything that tells its story uses the run's own
// moments: the investigation's started_at and finished_at, the action's proposal time, and the audit log,
// which holds the run that just played (once), in order, on a chain that still checks out (D1).
// While a run is in progress a re-run is refused as the backend refuses it: 409 investigation_running (D3).
// The incident's status after a run follows backend/app/investigations/service.py (D8).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { buildTimeline } from '@/lib/timeline'
import { s7IncidentId, s7Investigation, s7ProposedAction } from '@/mocks/s7'

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

async function freshStore(search: string) {
  vi.resetModules()
  window.history.replaceState({}, '', `/incidents/${s7IncidentId}${search}`)
  return import('@/mocks/store')
}
type Store = Awaited<ReturnType<typeof freshStore>>

/** A read that waits on the mock's own fetch delay, with the fake clock running. */
async function read<T>(promise: Promise<T>): Promise<T> {
  await vi.advanceTimersByTimeAsync(1000)
  return promise
}

async function playToEnd(store: Store) {
  await store.mockGetIncident(s7IncidentId) // the page's first read starts the run
  await vi.advanceTimersByTimeAsync(60_000)
}

const auditOldestFirst = async (store: Store) =>
  (await store.mockListAuditLog({ limit: 500 })).slice().sort((a, b) => a.id - b.id)

describe('a played run (D1)', () => {
  it('puts the run in the audit log once, at the run\'s own moments, in order, on a valid chain', async () => {
    const store = await freshStore('?mock=run')
    await playToEnd(store)
    const inv = await read(store.mockGetInvestigation(s7Investigation.id))
    const [action] = await store.mockListActions(s7IncidentId)
    const audit = await auditOldestFirst(store)

    const started = audit.filter((e) => e.event === 'investigation.started' && e.entity_id === s7Investigation.id)
    expect(started).toHaveLength(1)
    expect(started[0].at).toBe(inv.started_at)

    const proposed = audit.filter((e) => e.event === 'action.proposed' && e.entity_id === s7ProposedAction.id)
    expect(proposed).toHaveLength(1)
    expect(proposed[0].at).toBe(action.created_at)
    expect(Date.parse(action.created_at)).toBeGreaterThanOrEqual(Date.parse(inv.finished_at!))
    expect(audit.some((e) => e.event === 'hypothesis.proposed' && Date.parse(e.at) >= Date.parse(inv.started_at!))).toBe(true)

    const times = audit.map((e) => Date.parse(e.at))
    expect(times).toEqual([...times].sort((a, b) => a - b))
    expect(await store.mockVerifyAuditChain()).toMatchObject({ valid: true, checked_entries: audit.length })
  })

  it('gives the Timeline the same moments, with the proposal after the run that made it', async () => {
    const store = await freshStore('?mock=run')
    await playToEnd(store)
    const inv = await read(store.mockGetInvestigation(s7Investigation.id))
    const actions = await store.mockListActions(s7IncidentId)
    const alerts = (await store.mockListAlerts()).filter((a) => a.incident_id === s7IncidentId)
    const entries = buildTimeline({ alerts, investigation: inv, actions })
    const ids = entries.map((e) => e.id.split('-').slice(0, 2).join('-'))

    expect(ids.indexOf('inv-start')).toBeLessThan(ids.indexOf('inv-end'))
    expect(ids.indexOf('inv-end')).toBeLessThan(ids.indexOf('action-created'))
    const audit = await auditOldestFirst(store)
    const at = (event: string) => audit.find((e) => e.event === event)!.at
    expect(entries.find((e) => e.id.startsWith('inv-start'))!.at).toBe(at('investigation.started'))
    expect(entries.find((e) => e.id.startsWith('action-created'))!.at).toBe(at('action.proposed'))
  })

  it('does not keep the fixture\'s earlier record of the same run while it plays', async () => {
    const store = await freshStore('?mock=run')
    await store.mockGetIncident(s7IncidentId)
    const audit = await auditOldestFirst(store)
    expect(audit.some((e) => e.entity_id === s7Investigation.id || e.event === 'action.proposed')).toBe(false)
    expect(await store.mockVerifyAuditChain()).toMatchObject({ valid: true })
  })

  it('records no proposal for a run that failed, and still keeps a valid chain', async () => {
    const store = await freshStore('?mock=run-failed')
    await playToEnd(store)
    const audit = await auditOldestFirst(store)
    expect(audit.filter((e) => e.event === 'investigation.started')).toHaveLength(1)
    expect(audit.some((e) => e.event === 'action.proposed' || e.event === 'hypothesis.proposed')).toBe(false)
    expect(await store.mockVerifyAuditChain()).toMatchObject({ valid: true })
  })
})

describe('a re-run while a run is in progress (D3)', () => {
  it('is refused with 409 investigation_running, and accepted once the run has ended', async () => {
    const store = await freshStore('?mock=run')
    await store.mockGetIncident(s7IncidentId)
    const err = await store.mockRerunInvestigation(s7IncidentId).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 409, code: 'investigation_running' })

    await vi.advanceTimersByTimeAsync(60_000)
    await expect(store.mockRerunInvestigation(s7IncidentId)).resolves.toMatchObject({ status: 'queued' })
  })
})

describe('the incident after a run (D8)', () => {
  it('is open when the only run failed', async () => {
    const store = await freshStore('?mock=run-failed')
    await playToEnd(store)
    expect((await store.mockGetIncident(s7IncidentId)).incident.status).toBe('open')
  })

  it('stays diagnosed when a re-run fails after an earlier run had an answer', async () => {
    const store = await freshStore('?mock=rerun-failed')
    await store.mockGetIncident(s7IncidentId)
    await store.mockRerunInvestigation(s7IncidentId)
    await vi.advanceTimersByTimeAsync(60_000)
    expect((await store.mockGetIncident(s7IncidentId)).incident.status).toBe('diagnosed')
  })

  it('is diagnosed when the only run ended degraded', async () => {
    const store = await freshStore('?mock=run-degraded')
    await playToEnd(store)
    expect((await store.mockGetIncident(s7IncidentId)).incident.status).toBe('diagnosed')
  })
})
