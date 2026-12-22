import { describe, expect, it } from 'vitest'

import { trackerSteps } from '@/lib/stepTracker'

const states = (...args: Parameters<typeof trackerSteps>) => trackerSteps(...args).map((s) => s.state)

describe('trackerSteps', () => {
  it('walks the six steps in backend order', () => {
    expect(trackerSteps('queued').map((s) => s.key)).toEqual(['queued', 'collecting', 'scoring', 'gemini', 'verifying', 'done'])
  })
  it('running: done before, current at, waiting after', () => {
    expect(states('verifying')).toEqual(['done', 'done', 'done', 'done', 'current', 'waiting'])
  })
  it('done: all done', () => {
    expect(states('done')).toEqual(Array(6).fill('done'))
  })
  it('degraded: verifying skipped, the end marked degraded', () => {
    expect(states('degraded')).toEqual(['done', 'done', 'done', 'done', 'skipped', 'degraded'])
  })
  it('failed at a known step stops there', () => {
    expect(states('failed', 'gemini')).toEqual(['done', 'done', 'done', 'failed', 'waiting', 'waiting'])
  })
  it('failed at an unknown step marks only the end', () => {
    expect(states('failed')).toEqual(['waiting', 'waiting', 'waiting', 'waiting', 'waiting', 'failed'])
    expect(states('failed', 'queued')).toEqual(['failed', 'waiting', 'waiting', 'waiting', 'waiting', 'waiting'])
  })
  it('no status: everything waits', () => {
    expect(states(undefined)).toEqual(Array(6).fill('waiting'))
  })
})
