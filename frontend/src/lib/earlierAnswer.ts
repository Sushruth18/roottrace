/**
 * After a re-run ends without an answer, the page keeps the earlier run's answer below the failure,
 * read-only (DESIGN.md, "Failed re-run"). These pick when, and which run.
 */
import { formatUtcTimestamp } from '@/lib/statusStyles'
import type { HypothesisView, InvestigationSummary } from '@/types/api'

/** The latest run ended without hypotheses of its own: failed, or degraded with nothing ranked. */
export function keepsEarlierAnswer(
  latest: { status: string; hypotheses: readonly unknown[] } | null,
): boolean {
  return latest !== null && (latest.status === 'failed' || latest.status === 'degraded') && latest.hypotheses.length === 0
}

/**
 * The newest run before `latestId` that finished with a chance of an answer (done or degraded).
 * The list is newest first, as `GET /incidents/{id}/investigations` returns it.
 */
export function earlierRunId(
  runs: readonly InvestigationSummary[] | undefined,
  latestId: string,
): string | null {
  const found = runs?.find((r) => r.id !== latestId && (r.status === 'done' || r.status === 'degraded'))
  return found?.id ?? null
}

/** What the page knows after a re-run ended without an answer; null at any other time. */
export interface EarlierRuns {
  /** The latest run, the one that ended without an answer. */
  latestId: string
  /** The run whose answer is kept on the page, when there is one. */
  earlier: { id: string; started_at: string | null; model?: string | null; hypotheses?: readonly HypothesisView[] } | null
  /** Every run of the incident, newest first, once loaded. */
  runs: readonly InvestigationSummary[] | undefined
}

/** The one wording for anything shown from an earlier run: the earlier answer's heading uses it too. */
export function earlierRunLabel(startedAt: string | null | undefined): string {
  return `From the earlier run, started ${formatUtcTimestamp(startedAt, 'at an unknown time')}`
}

/**
 * The label for something that belongs to run `investigationId`, or null. Only after a re-run ended without
 * an answer, and only for a run that is known and is not the latest: nothing is guessed.
 */
export function runLabelFor(ctx: EarlierRuns | null, investigationId: string | null | undefined): string | null {
  if (!ctx || !investigationId || investigationId === ctx.latestId) return null
  const startedAt =
    investigationId === ctx.earlier?.id
      ? ctx.earlier.started_at
      : ctx.runs?.find((r) => r.id === investigationId)?.started_at
  return earlierRunLabel(startedAt)
}
