// The run state behind the Investigating tile: real steps only, in the backend's order.
import { describe, expect, it } from 'vitest'

import {
  EMPTY_RUN,
  elapsedMs,
  formatElapsed,
  observeInvestigation,
  parseStepEnvelope,
  reduceRun,
  runIsActive,
  stepRows,
  waitingSeconds,
  type RunState,
  type StepEvent,
} from '@/lib/investigationRun'

const T0 = Date.parse('2026-12-22T10:00:00Z')

function ev(
  step: string,
  atSeconds: number,
  extra: Partial<StepEvent> = {},
): StepEvent {
  return {
    investigationId: 'inv-1',
    step,
    at: new Date(T0 + atSeconds * 1000).toISOString(),
    detail: null,
    receivedAt: T0 + atSeconds * 1000,
    source: 'stream',
    ...extra,
  }
}

function play(...events: StepEvent[]): RunState {
  return events.reduce(reduceRun, EMPTY_RUN)
}

const states = (run: RunState) => stepRows(run).map((r) => `${r.step}:${r.state}`)

describe('steps follow events in order', () => {
  it('shows only the four backend steps, all waiting, before any event', () => {
    expect(states(EMPTY_RUN)).toEqual([
      'collecting:waiting',
      'scoring:waiting',
      'gemini:waiting',
      'verifying:waiting',
    ])
    expect(runIsActive(EMPTY_RUN)).toBe(false)
    expect(elapsedMs(EMPTY_RUN, T0)).toBeNull()
  })

  it('marks the reported step current and the ones before it done', () => {
    const run = play(ev('collecting', 0), ev('scoring', 4))
    expect(states(run)).toEqual([
      'collecting:done',
      'scoring:current',
      'gemini:waiting',
      'verifying:waiting',
    ])
    expect(runIsActive(run)).toBe(true)
  })

  it('ignores a duplicate event: same object back, so nothing re-renders', () => {
    const once = play(ev('collecting', 0), ev('scoring', 4))
    const twice = reduceRun(once, ev('scoring', 4, { receivedAt: T0 + 9000 }))
    expect(twice).toBe(once)
    expect(twice.lastChangeAt).toBe(T0 + 4000)
  })

  it('ignores a late event for an earlier step', () => {
    const run = play(ev('collecting', 0), ev('gemini', 8), ev('scoring', 4))
    expect(run.current).toBe('gemini')
    expect(states(run)).toEqual([
      'collecting:done',
      'scoring:done',
      'gemini:current',
      'verifying:waiting',
    ])
  })

  it('treats a skipped step as passed once a later one is reported', () => {
    const run = play(ev('gemini', 8, { source: 'poll' }))
    expect(states(run)).toEqual([
      'collecting:done',
      'scoring:done',
      'gemini:current',
      'verifying:waiting',
    ])
  })

  it('ignores unknown step names', () => {
    const before = play(ev('collecting', 0))
    expect(reduceRun(before, ev('reticulating', 3))).toBe(before)
  })

  it('keeps the evidence count the backend sent with gemini, and nothing before it', () => {
    const early = play(ev('collecting', 0, { detail: { source: 'live' } }), ev('scoring', 3))
    expect(early.evidenceCount).toBeNull()
    const run = reduceRun(early, ev('gemini', 5, { detail: { evidence: 14 } }))
    expect(run.evidenceCount).toBe(14)
  })
})

describe('outcomes', () => {
  it('done completes every step', () => {
    const run = play(ev('collecting', 0), ev('verifying', 30), ev('done', 33))
    expect(run.outcome).toBe('done')
    expect(states(run).every((s) => s.endsWith(':done'))).toBe(true)
    expect(runIsActive(run)).toBe(false)
  })

  it('degraded leaves verifying as not reached, never done', () => {
    const run = play(
      ev('collecting', 0),
      ev('gemini', 8),
      ev('degraded', 30, { detail: { degraded_reason: 'gemini timeout after 3 attempts' } }),
    )
    expect(run.outcome).toBe('degraded')
    expect(run.reason).toBe('gemini timeout after 3 attempts')
    expect(states(run)).toEqual([
      'collecting:done',
      'scoring:done',
      'gemini:done',
      'verifying:skipped',
    ])
  })

  it('failed marks the step it died in, and carries the reason', () => {
    const run = play(
      ev('collecting', 0),
      ev('scoring', 4),
      ev('failed', 6, { detail: { reason: 'telemetry source unreachable' } }),
    )
    expect(run.outcome).toBe('failed')
    expect(run.reason).toBe('telemetry source unreachable')
    expect(states(run)).toEqual([
      'collecting:done',
      'scoring:failed',
      'gemini:skipped',
      'verifying:skipped',
    ])
  })

  it('an outcome is final: later events for the run change nothing', () => {
    const run = play(ev('collecting', 0), ev('done', 30))
    expect(reduceRun(run, ev('scoring', 31))).toBe(run)
    expect(reduceRun(run, ev('failed', 32))).toBe(run)
  })
})

describe('a different investigation', () => {
  it('a re-run (a later event for a new id) starts over', () => {
    const first = play(ev('collecting', 0), ev('done', 30))
    const run = reduceRun(first, ev('collecting', 60, { investigationId: 'inv-2' }))
    expect(run.investigationId).toBe('inv-2')
    expect(run.outcome).toBeNull()
    expect(states(run)[0]).toBe('collecting:current')
  })

  it('a late event from an older run is ignored', () => {
    const run = play(ev('collecting', 60, { investigationId: 'inv-2' }))
    expect(reduceRun(run, ev('done', 30, { investigationId: 'inv-1' }))).toBe(run)
  })
})

describe('time', () => {
  it('elapsed counts from the first reported step, and stops at the outcome', () => {
    const live = play(ev('collecting', 0), ev('scoring', 4))
    expect(elapsedMs(live, T0 + 12_000)).toBe(12_000)
    const done = reduceRun(live, ev('done', 20))
    expect(elapsedMs(done, T0 + 99_000)).toBe(20_000)
  })

  it('never goes negative when the server clock is ahead of the browser', () => {
    const run = play(ev('collecting', 0))
    expect(elapsedMs(run, T0 - 5000)).toBe(0)
  })

  it('says nothing about waiting until no step has arrived for the threshold', () => {
    const run = play(ev('collecting', 0), ev('gemini', 8))
    expect(waitingSeconds(run, T0 + 8000 + 14_000)).toBeNull()
    expect(waitingSeconds(run, T0 + 8000 + 21_000)).toBe(21)
  })

  it('a new step resets the wait, and an outcome ends it', () => {
    const run = play(ev('collecting', 0), ev('gemini', 8))
    const next = reduceRun(run, ev('verifying', 40))
    expect(waitingSeconds(next, T0 + 41_000)).toBeNull()
    expect(waitingSeconds(reduceRun(next, ev('done', 42)), T0 + 99_000)).toBeNull()
  })
})

describe('formatElapsed', () => {
  it('shows minutes and whole seconds', () => {
    expect(formatElapsed(0)).toBe('0:00')
    expect(formatElapsed(7_900)).toBe('0:07')
    expect(formatElapsed(94_000)).toBe('1:34')
  })
})

describe('parseStepEnvelope', () => {
  const raw = (data: unknown) =>
    JSON.stringify({
      id: 'x',
      incident_id: 'INC-1',
      event: 'investigation.step',
      at: '2026-12-22T10:00:00Z',
      data,
    })

  it('reads the real envelope', () => {
    expect(
      parseStepEnvelope(
        raw({ investigation_id: 'inv-1', step: 'gemini', status: 'gemini', detail: { evidence: 9 } }),
        5,
      ),
    ).toEqual({
      investigationId: 'inv-1',
      step: 'gemini',
      at: '2026-12-22T10:00:00Z',
      detail: { evidence: 9 },
      receivedAt: 5,
      source: 'stream',
    })
  })

  it('returns null for anything malformed', () => {
    expect(parseStepEnvelope('{nope', 0)).toBeNull()
    expect(parseStepEnvelope(raw({ step: 'gemini' }), 0)).toBeNull()
    expect(parseStepEnvelope(raw(null), 0)).toBeNull()
  })
})

describe('observeInvestigation', () => {
  it('turns a fetched investigation into a polled step, with its real start time', () => {
    const run = reduceRun(
      EMPTY_RUN,
      observeInvestigation(
        {
          id: 'inv-9',
          status: 'gemini',
          started_at: '2026-12-22T10:00:00Z',
          finished_at: null,
        },
        T0 + 40_000,
      ),
    )
    expect(run.current).toBe('gemini')
    expect(run.polled).toBe(true)
    expect(elapsedMs(run, T0 + 40_000)).toBe(40_000)
  })

  it('keeps the start of the run when it reports the outcome', () => {
    const run = reduceRun(
      EMPTY_RUN,
      observeInvestigation(
        {
          id: 'inv-9',
          status: 'degraded',
          started_at: '2026-12-22T10:00:00Z',
          finished_at: '2026-12-22T10:00:50Z',
          degraded_reason: 'quota',
        },
        T0 + 60_000,
      ),
    )
    expect(run.outcome).toBe('degraded')
    expect(run.reason).toBe('quota')
    expect(elapsedMs(run, T0 + 99_000)).toBe(50_000)
  })
})
