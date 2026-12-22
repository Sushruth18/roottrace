import { Badge } from '@/components/ui/badge'
import { Section } from '@/components/layout/Section'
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
}: {
  failures: EvalFailure[]
  /** The report's k: attempts per run. Above 1, each row says which attempt it is. */
  attempts?: number | null
}) {
  const rows = groupFailures(failures)
  const showAttempt = (attempts ?? 1) > 1 || rows.some((row) => row.repetition > 1)

  return (
    <Section
      landmark
      title={rows.length === 0 ? 'Failures' : `Failures: ${failedRunsPhrase(rows)}`}
      description={
        rows.length === 0
          ? undefined
          : `${failedRunsBySystem(rows)}. Each row is one ${showAttempt ? 'attempt of a run' : 'run'} and system, with every reason it failed. Our own runs come first.`
      }
    >
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No failures recorded in this report.</p>
      ) : (
        <ul aria-label="Failed runs" className="flex flex-col divide-y">
          {rows.map((row) => (
            <li key={`${row.system}-${row.runId}-${row.repetition}`} className="flex flex-col gap-2 py-4 first:pt-0">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                <span translate="no" className="font-bold wrap-anywhere text-primary">
                  {row.runId}
                </span>
                <span translate="no" className="text-foreground">
                  {systemLabel(row.system)}
                </span>
                <span className="text-muted-foreground">{row.split} run</span>
                {showAttempt ? (
                  <span className="text-muted-foreground">
                    attempt {row.repetition}
                    {attempts && attempts > 1 ? ` of ${attempts}` : ''}
                  </span>
                ) : null}
              </div>

              <ul className="flex flex-col gap-1.5">
                {row.reasons.map((reason, index) => (
                  <li key={`${reason.kind}-${index}`} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
                    <Badge variant="outline" className={cn(FAILURE_STYLES[reason.kind] ?? 'border-line-strong text-muted-foreground')}>
                      {humanize(reason.kind)}
                    </Badge>
                    <span className="min-w-0 wrap-anywhere text-foreground">{reason.detail}</span>
                  </li>
                ))}
              </ul>

              <dl className="grid gap-x-8 gap-y-1 text-sm md:grid-cols-2">
                <div className="flex min-w-0 flex-wrap gap-x-2">
                  <dt className="text-muted-foreground">Answered</dt>
                  <dd translate="no" className="min-w-0 wrap-anywhere text-foreground">
                    {row.answer || '—'}
                  </dd>
                </div>
                <div className="flex min-w-0 flex-wrap gap-x-2">
                  <dt className="text-muted-foreground">Truth</dt>
                  <dd translate="no" className="min-w-0 wrap-anywhere text-foreground">
                    {row.truth || '—'}
                  </dd>
                </div>
              </dl>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}
