// A played run says where its telemetry comes from at the collecting step, as the backend's stream does
// (investigations/runner.py: the TelemetrySource in use). The S7 investigation is a replay (mode bundle), so
// its run must not say "live" and then show "Replay of telemetry captured at …" when it ends.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { s7IncidentId, s7Investigation } from '@/mocks/s7'

beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => {
  vi.useRealTimers()
  window.history.replaceState({}, '', '/')
})

describe('the collecting step of a played run', () => {
  it("names the investigation's own telemetry source", async () => {
    vi.resetModules()
    window.history.replaceState({}, '', `/incidents/${s7IncidentId}?mock=run`)
    const store = await import('@/mocks/store')
    const player = await import('@/mocks/runPlayer')
    const sources: unknown[] = []
    const stop = player.subscribeMockRun((message) => {
      if (message.kind !== 'step') return
      const { data } = JSON.parse(message.data)
      if (data.step === 'collecting') sources.push(data.detail?.source)
    })
    await store.mockGetIncident(s7IncidentId)
    await vi.advanceTimersByTimeAsync(60_000)
    stop()
    expect(s7Investigation.mode).toBe('bundle')
    expect(sources).toEqual(['bundle'])
  })
})
