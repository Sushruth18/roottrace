// Which earlier run's answer stays on the page after a re-run ends without one.
import { describe, expect, it } from 'vitest'

import { earlierRunId, earlierRunLabel, keepsEarlierAnswer, runLabelFor } from '@/lib/earlierAnswer'
import type { InvestigationSummary } from '@/types/api'

const run = (id: string, status: InvestigationSummary['status']): InvestigationSummary => ({
  id,
  status,
  mode: 'live',
  started_at: '2026-12-05T14:00:00Z',
  finished_at: '2026-12-05T14:01:00Z',
})

describe('keepsEarlierAnswer', () => {
  it('is true for a run that failed, or ended degraded with no hypotheses', () => {
    expect(keepsEarlierAnswer({ status: 'failed', hypotheses: [] })).toBe(true)
    expect(keepsEarlierAnswer({ status: 'degraded', hypotheses: [] })).toBe(true)
  })

  it('is false while a run is going, and for a run that has its own answer', () => {
    expect(keepsEarlierAnswer({ status: 'gemini', hypotheses: [] })).toBe(false)
    expect(keepsEarlierAnswer({ status: 'done', hypotheses: [] })).toBe(false)
    expect(keepsEarlierAnswer({ status: 'degraded', hypotheses: [{}] })).toBe(false)
    expect(keepsEarlierAnswer(null)).toBe(false)
  })
})

describe('earlierRunId', () => {
  it('is the newest finished run before the latest one (the list is newest first)', () => {
    const list = [run('c', 'failed'), run('b', 'done'), run('a', 'done')]
    expect(earlierRunId(list, 'c')).toBe('b')
  })

  it('skips earlier runs that failed too', () => {
    const list = [run('d', 'failed'), run('c', 'failed'), run('b', 'degraded'), run('a', 'done')]
    expect(earlierRunId(list, 'd')).toBe('b')
  })

  it('never returns the latest run, a run still going, or one when there is none', () => {
    expect(earlierRunId([run('a', 'done')], 'a')).toBeNull()
    expect(earlierRunId([run('b', 'failed'), run('a', 'failed')], 'b')).toBeNull()
    expect(earlierRunId([run('b', 'failed'), run('a', 'queued')], 'b')).toBeNull()
    expect(earlierRunId(undefined, 'b')).toBeNull()
  })
})

describe('runLabelFor', () => {
  const ctx = {
    latestId: 'c',
    earlier: { id: 'b', started_at: '2026-12-05T14:13:00Z' },
    runs: [run('c', 'failed'), run('b', 'done'), { ...run('a', 'done'), started_at: '2026-12-04T09:00:00Z' }],
  }

  it('says "From the earlier run" with the earlier answer\'s start time for anything from that run', () => {
    expect(runLabelFor(ctx, 'b')).toBe('From the earlier run, started 5 Dec 2026, 19:43:00 IST')
  })

  it("uses an older run's own start time", () => {
    expect(runLabelFor(ctx, 'a')).toBe('From the earlier run, started 4 Dec 2026, 14:30:00 IST')
  })

  it('labels nothing from the latest run, nothing it cannot place, and nothing without a failed re-run', () => {
    expect(runLabelFor(ctx, 'c')).toBeNull()
    expect(runLabelFor(ctx, null)).toBeNull()
    expect(runLabelFor(null, 'b')).toBeNull()
  })

  it('matches the earlier answer heading word for word', () => {
    expect(earlierRunLabel('2026-12-05T14:13:00Z')).toBe(runLabelFor(ctx, 'b'))
  })
})
