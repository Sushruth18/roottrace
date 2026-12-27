import { Badge } from '@/components/ui/badge'
import { EvalSection } from '@/components/evaluation/EvalSection'
import { failedRunsBySystem, failedRunsPhrase, groupFailures, systemLabel } from '@/lib/evalView'
import { humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { EvalFailure, EvalFailureKind } from '@/types/api'

const FAILURE_STYLES: Partial<Record<EvalFailureKind, string>> = {
  miss: 'border-critical text-critical-text',
  false_positive: 'border-critical text-critical-text',
  harmless_change: 'border-critical text-critical-text',
  invented_citation: 'border-critical text-critical-text',
  unsupported_citation: 'border-warning text-warning-text',
  degraded: 'border-warning text-warning-text',
  failed: 'border-critical text-critical-text',
}

/**
 * Every failure, always shown. One row per run and system, with all its reasons together: our own first,
 * then the baselines'. The count is of runs, not of entries in the report.
 */
export function FailureList({
  failures,
  attempts,
  attemptsOf,
}: {
  failures: EvalFailure[]
  /** The report's k: attempts per run. Above 1, each row says which attempt it is. */
  attempts?: number | null
  /** Attempts per run of each system, where one differs from k: a system with one has none to tell apart. */
  attemptsOf?: ReadonlyMap<string, number>
}) {
  const rows = groupFailures(failures)
  const showAttempt = (attempts ?? 1) > 1 || rows.some((row) => row.repetition > 1)

  return (
    <EvalSection
      title={rows.length === 0 ? 'Failures' : `Failures: ${failedRunsPhrase(rows)}`}
      description={
        rows.length === 0
          ? undefined
          : `${failedRunsBySystem(rows)}. Each row is one ${showAttempt ? 'attempt of a run' : 'run'} and system, with every reason it failed. Our own runs come first.`
      }
    >
      {rows.length === 0 ? (
        <p className="text-base">No failures recorded in this report.</p>
      ) : (
        <ul aria-label="Failed runs" className="flex flex-col divide-y divide-rule border-t-3 border-current">
          {rows.map((row) => (
            <li key={`${row.system}-${row.runId}-${row.repetition}`} className="flex flex-col gap-2 py-4">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-base">
                <span translate="no" className="font-mono text-[15px] wrap-anywhere">
                  {row.runId}
                </span>
                <span translate="no" className="font-bold">
                  {systemLabel(row.system)}
                </span>
                <span className="text-ink-muted">{row.split} run</span>
                {showAttempt && attemptsOf?.get(row.system) !== 1 ? (
                  <span className="text-ink-muted">
                    attempt {row.repetition}
                    {attempts && attempts > 1 ? ` of ${attempts}` : ''}
                  </span>
                ) : null}
              </div>

              <ul className="flex flex-col gap-1.5">
                {row.reasons.map((reason, index) => (
                  <li key={`${reason.kind}-${index}`} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-base">
                    <Badge variant="outline" className={cn(FAILURE_STYLES[reason.kind] ?? 'border-line-strong text-muted-foreground')}>
                      {humanize(reason.kind)}
                    </Badge>
                    <span className="min-w-0 wrap-anywhere">{reason.detail}</span>
                  </li>
                ))}
              </ul>

              <dl className="grid gap-x-8 gap-y-1 text-base md:grid-cols-2">
                <div className="flex min-w-0 flex-wrap gap-x-2">
                  <dt className="text-ink-muted">Answered</dt>
                  <dd translate="no" className="min-w-0 wrap-anywhere">
                    {row.answer || '—'}
                  </dd>
                </div>
                <div className="flex min-w-0 flex-wrap gap-x-2">
                  <dt className="text-ink-muted">Truth</dt>
                  <dd translate="no" className="min-w-0 wrap-anywhere">
                    {row.truth || '—'}
                  </dd>
                </div>
              </dl>
            </li>
          ))}
        </ul>
      )}
    </EvalSection>
  )
}
