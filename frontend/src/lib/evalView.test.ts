import { describe, expect, it } from 'vitest'

import real from '../../../eval/reports/2026-12-10/results.json'
import {
  failedRunsBySystem,
  failedRunsPhrase,
  formatInt,
  groupFailures,
  missesByCause,
  reportNote,
  scoreIntro,
  systemLabel,
} from '@/lib/evalView'
import { validateEvalResults } from '@/lib/evalValidation'
import type { EvalFailure, EvalResults } from '@/types/api'

const report = (): EvalResults => {
  const checked = validateEvalResults(structuredClone(real))
  if (!checked.ok) throw new Error(checked.error)
  return checked.data
}

describe('systemLabel', () => {
  it('uses the full names', () => {
    expect(systemLabel('RT')).toBe('Hypocenter')
    expect(systemLabel('B1')).toBe('Raw-log baseline (B1)')
    expect(systemLabel('B7')).toBe('B7')
  })
})

describe('scoreIntro', () => {
  it('counts the recorded failures and weighs one run, from the loaded report', () => {
    const intro = scoreIntro(report())!
    expect(intro.question).toContain('the cause of 11 recorded failures. ')
    expect(intro.sample).toMatch(/small sample/i)
    expect(intro.sample).toContain('9 points')
    expect(intro.sample).not.toMatch(/significan/i)
  })

  it('changes when the report changes', () => {
    const changed = report()
    for (const s of changed.summary) s.top1.all = { correct: 9, total: 25 }
    expect(scoreIntro(changed)!.question).toContain('25 recorded failures')
    expect(scoreIntro(changed)!.sample).toContain('4 points')
  })

  it('is null, not a division by zero, when no run had a known cause or there is no system', () => {
    const empty = report()
    for (const s of empty.summary) s.top1.all = { correct: 0, total: 0 }
    expect(scoreIntro(empty)).toBeNull()
    expect(scoreIntro({ ...report(), summary: [] })).toBeNull()
  })
})

describe('reportNote', () => {
  it('gives the runs per system, the model and the date, all read from the report', () => {
    expect(reportNote(report())).toBe('12 runs each, one attempt per run, on gemini-3.5-flash-lite, 10 Dec 2026.')
    const changed = report()
    for (const s of changed.summary) s.models = ['some-other-model']
    changed.runs = changed.runs.slice(0, 20)
    changed.generated_at = '2026-12-26T20:00:00Z' // the 27th in India
    expect(reportNote(changed)).toBe('10 runs each, one attempt per run, on some-other-model, 27 Dec 2026.')
  })
})

describe('formatInt', () => {
  it('sends a half to the even number, as report.md does', () => {
    expect([11574.5, 788.5, 11575.5, 2.4].map(formatInt)).toEqual(['11,574', '788', '11,576', '2'])
  })
})

describe('missesByCause', () => {
  it('has only our own runs with a known cause that were not right, the biggest group first', () => {
    const groups = missesByCause(report())
    expect(groups.map((g) => [g.cause, g.misses.map((m) => m.runId)])).toEqual([
      ['Slow connections', ['r-20261205-003', 'r-20261206-005', 'r-20261207-002']],
      ['Memory running out', ['r-20261206-008', 'r-20261206-009']],
    ])
  })
})

describe('groupFailures', () => {
  const rows = groupFailures(report().failures)

  it('has one row per run and system, however many reasons it has', () => {
    expect(report().failures).toHaveLength(20)
    expect(rows).toHaveLength(16)
    const keys = rows.map((r) => `${r.runId}|${r.system}`)
    expect(new Set(keys).size).toBe(keys.length)
  })

  it('keeps all the reasons of a run together', () => {
    const row = rows.find((r) => r.runId === 'r-20261207-002' && r.system === 'RT')!
    expect(row.reasons.map((r) => r.kind)).toEqual(['miss', 'false_positive', 'harmless_change'])
    expect(row.reasons[2].detail).toMatch(/harmless change marked likely_causal/)
  })

  it('lists our own misses before the baseline’s', () => {
    expect(rows.slice(0, 5).map((r) => r.system)).toEqual(['RT', 'RT', 'RT', 'RT', 'RT'])
    expect(rows.slice(5).every((r) => r.system === 'B1')).toBe(true)
  })

  it('orders runs by id inside each system', () => {
    const ours = rows.filter((r) => r.system === 'RT').map((r) => r.runId)
    expect(ours).toEqual([...ours].sort())
  })

  it('keeps the answer and the truth of the run', () => {
    const row = rows.find((r) => r.runId === 'r-20261205-003' && r.system === 'RT')!
    expect(row.answer).toBe('order / cpu_saturation (medium)')
    expect(row.truth).toBe('payment / network_latency')
    expect(row.split).toBe('dev')
  })

  it('is empty without failures', () => {
    expect(groupFailures([])).toEqual([])
  })
})

describe('groupFailures with more than one attempt per run (k > 1)', () => {
  const failure = (run_id: string, system: string, repetition: number, kind: EvalFailure['kind'] = 'miss'): EvalFailure => ({
    ...report().failures[0],
    run_id,
    system,
    repetition,
    kind,
  })
  const failures = [
    failure('r-1', 'RT', 1),
    failure('r-1', 'RT', 1, 'false_positive'),
    failure('r-1', 'RT', 2),
    failure('r-1', 'RT', 3),
    failure('r-2', 'RT', 2),
    failure('r-1', 'B1', 1),
  ]
  const rows = groupFailures(failures)

  it('keeps one row per run, system and attempt, with the attempt on it', () => {
    expect(rows.map((r) => `${r.system}|${r.runId}|${r.repetition}`)).toEqual([
      'RT|r-1|1',
      'RT|r-1|2',
      'RT|r-1|3',
      'RT|r-2|2',
      'B1|r-1|1',
    ])
    expect(rows[0].reasons.map((r) => r.kind)).toEqual(['miss', 'false_positive'])
  })

  it('counts runs, not attempts', () => {
    expect(failedRunsPhrase(rows)).toBe('3 runs failed, in 5 attempts')
    expect(failedRunsBySystem(rows)).toBe('2 for Hypocenter, 1 for Raw-log baseline (B1)')
  })

  it('says nothing about attempts when each run failed once', () => {
    const once = groupFailures([failure('r-1', 'RT', 1), failure('r-2', 'RT', 1)])
    expect(failedRunsPhrase(once)).toBe('2 runs failed')
    expect(failedRunsPhrase(groupFailures([failure('r-1', 'RT', 1)]))).toBe('1 run failed')
  })
})
