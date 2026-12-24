import { describe, expect, it } from 'vitest'

import real from '../../../eval/reports/2026-12-10/results.json'
import { buildHeadline, failedRunsBySystem, failedRunsPhrase, groupFailures, systemLabel } from '@/lib/evalView'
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

describe('buildHeadline', () => {
  it('reports, from the loaded report, how often each system put the right cause first', () => {
    const text = buildHeadline(report()).join('\n')
    expect(text).toContain('Hypocenter')
    expect(text).toContain('6 of 11')
    expect(text).toContain('(55%)')
    expect(text).toContain('Raw-log baseline (B1)')
    expect(text).toContain('1 of 11')
    expect(text).toContain('(9%)')
  })

  it('gives input tokens per run, the number of runs and the model, all read from the report', () => {
    const text = buildHeadline(report()).join('\n')
    expect(text).toContain('11,260')
    expect(text).toContain('59,126')
    expect(text).toContain('12 runs per system')
    expect(text).toContain('gemini-3.5-flash-lite')
  })

  it('changes when the report changes', () => {
    const changed = report()
    const rt = changed.summary.find((s) => s.system === 'RT')!
    rt.top1.all = { correct: 9, total: 11 }
    rt.tokens.input = { mean: 8000, median: 8000, max: 9000, n: 12 }
    rt.models = ['some-other-model']
    changed.runs = changed.runs.filter((r) => r.repetition === 1).slice(0, 20)
    const text = buildHeadline(changed).join('\n')
    expect(text).toContain('9 of 11')
    expect(text).toContain('(82%)')
    expect(text).not.toContain('6 of 11')
    expect(text).toContain('8,000')
    expect(text).toContain('some-other-model')
    expect(text).toContain('10 runs per system')
  })

  it('says it is a small sample, with the weight of one run taken from the report', () => {
    const text = buildHeadline(report()).join('\n')
    expect(text).toMatch(/small sample/i)
    expect(text).toContain('9 points')
    expect(text).not.toMatch(/significan/i)
  })

  it('does not divide by zero when no run had a known cause', () => {
    const empty = report()
    for (const s of empty.summary) s.top1.all = { correct: 0, total: 0 }
    const text = buildHeadline(empty).join('\n')
    expect(text).not.toContain('NaN')
    expect(text).toMatch(/no runs with a known cause/i)
  })

  it('is empty for a report with no systems', () => {
    const none = report()
    none.summary = []
    expect(buildHeadline(none)).toEqual([])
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
