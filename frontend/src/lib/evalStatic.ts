import rawDec10EvalResults from '../../../eval/reports/2026-12-10/results.json'
import { validateEvalResults } from '@/lib/evalValidation'
import type { EvalResults } from '@/types/api'

/**
 * Validates and returns the statically bundled Dec 10 evaluation report.
 */
export function getStaticEvalResults(): EvalResults {
  const result = validateEvalResults(rawDec10EvalResults)
  if (!result.ok) {
    throw new Error(`Invalid bundled evaluation report: ${result.error}`)
  }
  return result.data
}
