import rawBundledEvalResults from '../../../eval/reports/2026-12-26/results.json'
import { validateEvalResults } from '@/lib/evalValidation'
import type { EvalResults } from '@/types/api'

/**
 * Validates and returns the statically bundled evaluation report.
 */
export function getStaticEvalResults(): EvalResults {
  const result = validateEvalResults(rawBundledEvalResults)
  if (!result.ok) {
    throw new Error(`Invalid bundled evaluation report: ${result.error}`)
  }
  return result.data
}
