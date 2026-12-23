/**
 * The evaluation result the landing page states, read from the same bundled report the Evaluation page shows
 * when it runs against the backend (eval/reports/2026-12-10/results.json, through getStaticEvalResults), with
 * the Evaluation page's own helpers. Nothing here is typed in by hand.
 */
import { getStaticEvalResults } from '@/lib/evalStatic'
import { formatInt, OUR_SYSTEM, runsPerSystem, systemLabel } from '@/lib/evalView'
import type { EvalResults, EvalSystemSummary } from '@/types/api'

export interface SystemResult {
  label: string
  correct: number
  total: number
  /** Whole percent, as the Evaluation page rounds it. */
  percent: number
  /** Mean input tokens per run, formatted ("11,260"), or null if the report has none. */
  inputTokens: string | null
  /** The same mean, unrounded, for drawing. */
  inputTokensMean: number | null
}

export interface LandingResults {
  ours: SystemResult
  baseline: SystemResult
  /** Runs per system, when every system has the same number; otherwise null. */
  runs: number | null
  /** Attempts per run (the report's k). */
  attempts: number | null
  models: string[]
  /** How many points one run moves our rate by. */
  pointsPerRun: number
}

function systemResult(s: EvalSystemSummary): SystemResult {
  const { correct, total } = s.top1.all
  return {
    label: systemLabel(s.system),
    correct,
    total,
    percent: total > 0 ? Math.round((correct / total) * 100) : 0,
    inputTokens: s.tokens.input ? formatInt(s.tokens.input.mean) : null,
    inputTokensMean: s.tokens.input ? s.tokens.input.mean : null,
  }
}

export function landingResults(report: EvalResults = getStaticEvalResults()): LandingResults {
  const ours = report.summary.find((s) => s.system === OUR_SYSTEM)
  const baseline = report.summary.find((s) => s.system !== OUR_SYSTEM)
  if (!ours || !baseline) throw new Error('The bundled evaluation report needs our system and a baseline')
  const counts = [...new Set(runsPerSystem(report).values())]
  return {
    ours: systemResult(ours),
    baseline: systemResult(baseline),
    runs: counts.length === 1 ? counts[0] : null,
    attempts: typeof report.k === 'number' ? report.k : null,
    models: [...new Set(report.summary.flatMap((s) => s.models))],
    pointsPerRun: ours.top1.all.total > 0 ? Math.round(100 / ours.top1.all.total) : 0,
  }
}
