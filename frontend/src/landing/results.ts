/**
 * The evaluation result the landing page states, read from the same bundled report the Evaluation page shows
 * when it runs against the backend (eval/reports/2026-12-10/results.json, through getStaticEvalResults), with
 * the Evaluation page's own helpers. Nothing here is typed in by hand.
 */
import { getStaticEvalResults } from '@/lib/evalStatic'
import { OUR_SYSTEM, systemLabel } from '@/lib/evalView'
import type { EvalResults, EvalSystemSummary } from '@/types/api'

export interface SystemResult {
  label: string
  correct: number
  total: number
}

export interface LandingResults {
  ours: SystemResult
  baseline: SystemResult
  /** Attempts per run (the report's k). */
  attempts: number | null
}

function systemResult(s: EvalSystemSummary): SystemResult {
  const { correct, total } = s.top1.all
  return { label: systemLabel(s.system), correct, total }
}

export function landingResults(report: EvalResults = getStaticEvalResults()): LandingResults {
  const ours = report.summary.find((s) => s.system === OUR_SYSTEM)
  const baseline = report.summary.find((s) => s.system !== OUR_SYSTEM)
  if (!ours || !baseline) throw new Error('The bundled evaluation report needs our system and a baseline')
  return {
    ours: systemResult(ours),
    baseline: systemResult(baseline),
    attempts: typeof report.k === 'number' ? report.k : null,
  }
}
