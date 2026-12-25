/**
 * Evaluation reports for tests. The first is the one the app ships with; the others are made from it and are
 * invented. They live here, not in src/mocks, so no invented number can reach a screen.
 */
import real from '../../../eval/reports/2026-12-10/results.json'
import { validateEvalResults } from '@/lib/evalValidation'
import type { EvalResults, EvalRun, EvalSystemSummary } from '@/types/api'

export function realReport(): EvalResults {
  const checked = validateEvalResults(structuredClone(real))
  if (!checked.ok) throw new Error(checked.error)
  return checked.data
}

export const summaryOf = (report: EvalResults, system: string): EvalSystemSummary =>
  report.summary.find((s) => s.system === system)!

export const hasCause = (run: EvalRun) => run.kind === 'fault' || run.kind === 'coincidental'

/** The real report with more systems: copies of the baseline under new keys, each with its own model and score. */
export function reportWithSystems(count: 1 | 2 | 3 | 4): EvalResults {
  const report = realReport()
  const extra = ['B2', 'B3'].slice(0, Math.max(0, count - 2))
  extra.forEach((system, i) => {
    const base = structuredClone(summaryOf(report, 'B1'))
    report.summary.push({ ...base, system, models: [`other-model-${i + 1}`], top1: { ...base.top1, all: { correct: 3 + i, total: 11 } } })
    const copied = report.runs.filter((r) => r.system === 'B1').map((r) => ({ ...structuredClone(r), system, model: `other-model-${i + 1}` }))
    report.runs.push(...copied)
    report.failures.push(...report.failures.filter((f) => f.system === 'B1').map((f) => ({ ...f, system })))
  })
  if (count === 1) {
    report.summary = report.summary.filter((s) => s.system === 'RT')
    report.runs = report.runs.filter((r) => r.system === 'RT')
    report.failures = report.failures.filter((f) => f.system === 'RT')
  }
  return report
}

/** The real report as if our system had been right every time. */
export function reportWithoutMisses(): EvalResults {
  const report = realReport()
  for (const run of report.runs) if (run.system === 'RT' && hasCause(run)) run.correct_top1 = true
  report.failures = report.failures.filter((f) => f.system !== 'RT')
  summaryOf(report, 'RT').top1.all = { correct: 11, total: 11 }
  return report
}

/**
 * Three attempts per run, and a baseline that calls no model: it has no model name and no tokens, answered each run
 * once, and its control measures do not apply (docs/eval/a0-b2-baselines.md).
 */
export function reportWithModelFreeBaseline(): EvalResults {
  const report = reportWithAttempts(3)
  const base = structuredClone(summaryOf(realReport(), 'B1'))
  report.summary.push({
    ...base,
    system: 'B2',
    models: [],
    top1: { ...base.top1, all: { correct: 0, total: 11 } },
    no_cause_correct: null,
    coincidental_ok: null,
    false_positives: null,
    tokens: { input: null, output: null, thinking: null },
    cost_usd: { stats: null, total: null, unknown: 0 },
  })
  const once = realReport()
  report.runs.push(...once.runs.filter((r) => r.system === 'B1').map((r) => ({ ...r, system: 'B2', model: null })))
  report.failures.push(...once.failures.filter((f) => f.system === 'B1').map((f) => ({ ...f, system: 'B2' })))
  return report
}

/** Every run answered k times, each time as in the real report. */
export function reportWithAttempts(k: number): EvalResults {
  const report = realReport()
  const again = <T extends { repetition: number }>(rows: T[]) =>
    rows.flatMap((row) => Array.from({ length: k }, (_, i) => ({ ...structuredClone(row), repetition: i + 1 })))
  report.k = k
  report.runs = again(report.runs)
  report.failures = again(report.failures)
  for (const s of report.summary) s.top1.all = { correct: s.top1.all.correct * k, total: s.top1.all.total * k }
  return report
}

const right = (run: EvalRun) => run.answer !== null && run.answer.service === run.truth?.service

/**
 * Made up, in the shape docs/eval/results-format.md gives the next report: four systems and ten recordings, all
 * with a known cause. RT and B1 answered each twice, A0 and B2, which call no model, once. B2 names a service
 * and never a cause, so its cause scores are 0 of 0. RT is wrong in 9 of its 20 answers, and on one recording
 * only in the second.
 */
export function reportWithFourSystemsTwoTries(): EvalResults {
  const report = realReport()
  const recordings = [...new Set(report.runs.filter(hasCause).map((r) => r.run_id))].slice(0, 10)
  const onceBetter = recordings[0]
  const of = (system: string) => report.runs.filter((r) => r.system === system && recordings.includes(r.run_id))
  const wrong = { service: 'order' as const, category: 'unknown' as const, level: 'low' as const }

  const twice = ['RT', 'B1'].flatMap((system) =>
    of(system).flatMap((run) => [1, 2].map((repetition): EvalRun => ({ ...structuredClone(run), repetition, split: 'test' }))),
  )
  for (const run of twice) {
    if (run.system !== 'RT' || run.run_id !== onceBetter || run.repetition !== 2) continue
    Object.assign(run, { answer: wrong, correct_top1: false, in_top3: false })
  }
  const byRule = { repetition: 1, split: 'test', model: null, cited: 0, invented: 0, tokens_input: 0, tokens_output: 0, cost_usd: 0 } as const
  const a0 = of('RT').map((run, i): EvalRun => {
    const correct = i % 3 === 0
    const answer = correct ? { service: run.truth!.service!, category: run.truth!.categories[0], level: 'medium' as const } : wrong
    return { ...structuredClone(run), ...byRule, system: 'A0', answer, correct_top1: correct, in_top3: correct }
  })
  const b2 = of('RT').map((run): EvalRun => ({
    ...structuredClone(run), ...byRule, system: 'B2', answer: wrong, correct_top1: null, in_top3: null, coincidental_ok: null,
  }))
  const runs = [...twice, ...a0, ...b2]

  const none = { correct: 0, total: 0 }
  const zero = { mean: 0, median: 0, max: 0, n: 10 }
  const splits = (rows: EvalRun[], isRight: (run: EvalRun) => boolean) => {
    const all = { correct: rows.filter(isRight).length, total: rows.length }
    return { test: all, dev: none, all }
  }
  const summary = ['RT', 'A0', 'B1', 'B2'].map((system): EvalSystemSummary => {
    const rows = runs.filter((r) => r.system === system)
    const ruled = system === 'A0' || system === 'B2'
    const base = structuredClone(summaryOf(report, ruled ? 'B1' : system))
    const cause = system === 'B2' ? { test: none, dev: none, all: none } : splits(rows, (r) => r.correct_top1 === true)
    return {
      ...base,
      system,
      models: ruled ? [] : ['gemini-3.6-flash'],
      top1: cause,
      top3: system === 'B2' ? cause : splits(rows, (r) => r.in_top3 === true),
      service_top1: splits(rows, right),
      false_positives: { count: 0, total: 0, unanswered: 0 },
      no_cause_correct: none,
      coincidental_ok: none,
      // No model: no tokens and no cost, which is 0 and not "unknown".
      ...(ruled && { tokens: { input: zero, output: zero, thinking: zero }, cost_usd: { stats: zero, total: 0, unknown: 0 } }),
    }
  })
  return {
    ...report,
    eval_id: 'made-up-four-systems',
    generated_at: '2026-12-27T10:00:00+00:00',
    k: 2,
    answers_per_run: { RT: 2, A0: 1, B1: 2, B2: 1 },
    rules: { A0: 'a0_rules_v1', B2: 'b2_loudest_v1' },
    summary,
    citation_grades: null,
    runs: runs.map((run) => ({ ...run, model: run.model && 'gemini-3.6-flash' })),
    failures: runs
      .filter((run) => (run.system === 'B2' ? !right(run) : !run.correct_top1))
      .map((run) => ({
        run_id: run.run_id,
        system: run.system,
        repetition: run.repetition,
        split: run.split,
        kind: 'miss',
        detail: right(run) ? 'wrong category' : 'wrong service',
        answer: run.answer ? `${run.answer.service} / ${run.answer.category} (${run.answer.level})` : 'none',
        truth: `${run.truth!.service} / ${run.truth!.categories.join(' or ')}`,
      })),
    threats: ['Answers per run: RT 2, A0 1, B1 2, B2 1. Every answer counts in a rate.'],
  }
}
