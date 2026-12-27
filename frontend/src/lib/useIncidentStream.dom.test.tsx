// The incident's event stream when it drops: refresh after a gap, reopen a closed stream with backoff,
// and leave nothing running after the page goes. EventSource is a stand-in: no request is sent anywhere.
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { actionsPollMs, queryKeys } from '@/lib/queries'
import { STREAM_RETRY_BASE_MS, STREAM_RETRY_MAX_MS, useIncidentStream } from '@/lib/useIncidentStream'
import { makeAction } from '@/test/actionFixtures'

vi.mock('@/lib/config', () => ({ USE_MOCKS: false, API_BASE_URL: '' }))

class FakeEventSource {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  static all: FakeEventSource[] = []
  readonly url: string
  readyState = FakeEventSource.CONNECTING
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  listeners = new Map<string, Set<(e: MessageEvent) => void>>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.all.push(this)
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set())
    this.listeners.get(type)!.add(fn)
  }
  removeEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners.get(type)?.delete(fn)
  }
  close() {
    this.closed = true
    this.readyState = FakeEventSource.CLOSED
  }
  // What the browser does:
  open() {
    this.readyState = FakeEventSource.OPEN
    this.onopen?.()
  }
  /** A drop the browser retries on its own. */
  drop() {
    this.readyState = FakeEventSource.CONNECTING
    this.onerror?.()
  }
  /** A failure the browser gives up on (an error status, a wrong content type). */
  fail() {
    this.readyState = FakeEventSource.CLOSED
    this.onerror?.()
  }
}

const live = () => FakeEventSource.all.filter((s) => !s.closed)

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const hook = renderHook(() => useIncidentStream('INC-0017'), { wrapper })
  return { client, invalidate, ...hook }
}

const invalidatedKeys = (spy: { mock: { calls: unknown[][] } }) =>
  spy.mock.calls.map(([filters]) => JSON.stringify((filters as { queryKey?: unknown } | undefined)?.queryKey))

beforeEach(() => {
  FakeEventSource.all = []
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('useIncidentStream after a gap', () => {
  it('does not refetch on the first open', () => {
    const { invalidate } = setup()
    act(() => FakeEventSource.all[0].open())
    expect(invalidate).not.toHaveBeenCalled()
  })

  it('refetches the incident and its actions when the stream reopens after a drop', () => {
    const { invalidate, result } = setup()
    const source = FakeEventSource.all[0]
    act(() => source.open())
    act(() => source.drop())
    expect(result.current.connectionState).toBe('reconnecting')
    act(() => source.open())
    expect(result.current.connectionState).toBe('live')
    const keys = invalidatedKeys(invalidate)
    expect(keys).toContain(JSON.stringify(queryKeys.incident('INC-0017')))
    expect(keys).toContain(JSON.stringify(queryKeys.actions('INC-0017')))
  })
})

describe('useIncidentStream when the browser gives up', () => {
  it('opens a new stream after a backoff that doubles, up to a ceiling', () => {
    const { result } = setup()
    act(() => FakeEventSource.all[0].fail())
    expect(result.current.connectionState).toBe('reconnecting')
    expect(FakeEventSource.all[0].closed).toBe(true)
    expect(FakeEventSource.all).toHaveLength(1)

    act(() => vi.advanceTimersByTime(STREAM_RETRY_BASE_MS - 1))
    expect(FakeEventSource.all).toHaveLength(1)
    act(() => vi.advanceTimersByTime(1))
    expect(FakeEventSource.all).toHaveLength(2)

    act(() => FakeEventSource.all[1].fail())
    act(() => vi.advanceTimersByTime(STREAM_RETRY_BASE_MS * 2 - 1))
    expect(FakeEventSource.all).toHaveLength(2)
    act(() => vi.advanceTimersByTime(1))
    expect(FakeEventSource.all).toHaveLength(3)

    for (let i = 0; i < 10; i++) {
      act(() => FakeEventSource.all[FakeEventSource.all.length - 1].fail())
      act(() => vi.advanceTimersByTime(STREAM_RETRY_MAX_MS))
    }
    expect(live()).toHaveLength(1)
  })

  it('starts the backoff over once a stream opens, and refetches then', () => {
    const { invalidate, result } = setup()
    act(() => FakeEventSource.all[0].fail())
    act(() => vi.advanceTimersByTime(STREAM_RETRY_BASE_MS))
    act(() => FakeEventSource.all[1].fail())
    act(() => vi.advanceTimersByTime(STREAM_RETRY_BASE_MS * 2))
    act(() => FakeEventSource.all[2].open())
    expect(result.current.connectionState).toBe('live')
    expect(invalidatedKeys(invalidate)).toContain(JSON.stringify(queryKeys.actions('INC-0017')))

    act(() => FakeEventSource.all[2].fail())
    act(() => vi.advanceTimersByTime(STREAM_RETRY_BASE_MS))
    expect(FakeEventSource.all).toHaveLength(4)
  })

  it('keeps only one stream open at a time', () => {
    setup()
    act(() => FakeEventSource.all[0].fail())
    act(() => vi.advanceTimersByTime(STREAM_RETRY_BASE_MS))
    act(() => FakeEventSource.all[1].open())
    expect(live()).toHaveLength(1)
  })

  it('leaves no stream and no timer behind when the page goes', () => {
    const { unmount } = setup()
    act(() => FakeEventSource.all[0].fail())
    unmount()
    act(() => vi.advanceTimersByTime(STREAM_RETRY_MAX_MS * 4))
    expect(FakeEventSource.all).toHaveLength(1)
    expect(live()).toHaveLength(0)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('closes an open stream when the page goes', () => {
    const { unmount } = setup()
    act(() => FakeEventSource.all[0].open())
    unmount()
    expect(live()).toHaveLength(0)
  })
})

describe('what may stop an action', () => {
  const send = (event: string, data: object) =>
    act(() => {
      const raw = JSON.stringify({ id: '1', incident_id: 'INC-0017', event, data, at: '2026-12-13T14:00:00Z' })
      FakeEventSource.all[0].listeners.get(event)!.forEach((fn) => fn({ data: raw } as MessageEvent))
    })
  const ACTIONS = JSON.stringify(queryKeys.actions('INC-0017'))

  it.each([
    ['a review', 'hypothesis.updated', { investigation_id: 'inv-1', hypothesis_id: 'hyp-1', rank: 1, status: 'human_rejected' }],
    ['a run that ended', 'investigation.step', { investigation_id: 'inv-2', step: 'done', status: 'done' }],
  ])('%s reads the actions again', (_name, event, data) => {
    const { invalidate } = setup()
    send(event, data)
    expect(invalidatedKeys(invalidate)).toContain(ACTIONS)
  })

  it('re-reads ConfigMap actions without replaying stale or duplicate statuses into the cache', () => {
    const { client, invalidate } = setup()
    const key = queryKeys.actions('INC-0017')
    const terminal = makeAction({ action_id: 'revert_configmap', status: 'failed', result: { outcome: 'needs_inspection', needs_inspection: true } })
    client.setQueryData(key, [terminal])
    for (const status of ['executed', 'executed', 'executing']) send('action.updated', { action_id: terminal.id, status })
    expect(invalidatedKeys(invalidate).filter(k => k === ACTIONS)).toHaveLength(3)
    expect(client.getQueryData(key)).toEqual([terminal])
    expect(actionsPollMs([{ ...terminal, status: 'executing' }], 0)).toBe(5000)
    expect(actionsPollMs([terminal], 3000)).toBe(3000)
  })

  it('a step on the way does not', () => {
    const { invalidate } = setup()
    send('investigation.step', { investigation_id: 'inv-2', step: 'gemini', status: 'gemini' })
    expect(invalidatedKeys(invalidate)).toContain(JSON.stringify(queryKeys.investigation('inv-2')))
    expect(invalidatedKeys(invalidate)).not.toContain(ACTIONS)
  })
})

describe('actionsPollMs', () => {
  const idle = [makeAction({ status: 'dry_run_done' })]
  const running = [makeAction({ status: 'executing' })]

  it('polls while the stream is down, whatever the actions are doing', () => {
    expect(actionsPollMs(idle, 3000)).toBe(3000)
    expect(actionsPollMs(undefined, 3000)).toBe(3000)
  })

  it('polls an action in flight even while the stream is up', () => {
    expect(actionsPollMs(running, 0)).toBe(5000)
    expect(actionsPollMs(running, 3000)).toBe(3000)
  })

  it('polls an open action the server allows: nothing on the stream says when it stops allowing it', () => {
    expect(actionsPollMs(idle, 0)).toBe(5000)
    expect(actionsPollMs([makeAction({ status: 'approved', still_allowed: true })], 0)).toBe(5000)
  })

  it('does not poll when the stream is up and nothing is open or in flight', () => {
    expect(actionsPollMs([makeAction({ status: 'dry_run_done', still_allowed: false })], 0)).toBe(false)
    expect(actionsPollMs([makeAction({ status: 'blocked' }), makeAction({ status: 'verified' })], 0)).toBe(false)
    expect(actionsPollMs(null, 0)).toBe(false)
  })
})
