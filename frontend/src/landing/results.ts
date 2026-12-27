/**
 * The evaluation result the landing page states, read from the same bundled report the Evaluation page shows
 * (through getStaticEvalResults), with the Evaluation page's own helpers. Nothing here is typed in by hand.
 */
import { getStaticEvalResults } from '@/lib/evalStatic'
import { attemptsBySystem, OUR_SYSTEM, RAW_LOGS, recordingsWithCause, systemLabel } from '@/lib/evalView'
import { formatIstDate } from '@/lib/time'
import type { EvalResults } from '@/types/api'

export interface SystemResult {
  label: string
  /** Right answers, out of every answer to a recording with a known cause. */
  correct: number
  total: number
}

export interface LandingResults {
  ours: SystemResult
  /** Always the raw-log baseline: the page describes it as the same AI with only the logs and the alerts. */
  baseline: SystemResult
  /** Recorded failures, each counted once however many times it was asked about. */
  recordings: number
  /** Tries at each recording: the most either of the two had. */
  tries: number
  sameTries: boolean
  /** The IST day the report was made: "10 Dec 2026". */
  measuredOn: string
}

export function landingResults(report: EvalResults = getStaticEvalResults()): LandingResults {
  const result = (system: string): SystemResult => {
    const summary = report.summary.find((s) => s.system === system)
    if (!summary) throw new Error(`The bundled evaluation report has no ${system}: the landing page compares ${OUR_SYSTEM} with ${RAW_LOGS}`)
    const { correct, total } = summary.top1.all
    return { label: systemLabel(system), correct, total }
  }
  const attempts = attemptsBySystem(report)
  const tries = [OUR_SYSTEM, RAW_LOGS].map((system) => attempts.get(system) ?? 1)
  return {
    ours: result(OUR_SYSTEM),
    baseline: result(RAW_LOGS),
    recordings: recordingsWithCause(report),
    tries: Math.max(...tries),
    sameTries: tries[0] === tries[1],
    measuredOn: formatIstDate(report.generated_at),
  }
}
