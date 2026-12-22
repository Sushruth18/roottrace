import { Section } from '@/components/layout/Section'
import { formatInt, systemLabel } from '@/lib/evalView'
import { formatUtcTimestamp } from '@/lib/statusStyles'
import type { EvalResults } from '@/types/api'

/** Where the report came from: commit, prompts, token cap. After the results, because it is about the report, not the answer. */
export function ReportDetails({ report, filename }: { report: EvalResults; filename?: string }) {
  const items: [label: string, value: string][] = [
    ...(filename ? ([['File', filename]] as [string, string][]) : []),
    ['Evaluation', report.eval_id],
    ['Generated', formatUtcTimestamp(report.generated_at)],
    ['Git commit', `${report.git_sha ?? '—'}${report.git_dirty ? ' (uncommitted changes)' : ''}`],
    ['Repetitions (k)', String(report.k ?? '—')],
    ['Raw-log baseline (B1) token cap', typeof report.b1_token_cap === 'number' ? formatInt(report.b1_token_cap) : '—'],
    ...Object.entries(report.prompts ?? {}).map(
      ([system, info]): [string, string] => [`${systemLabel(system)} prompt`, `${info.version} (${info.sha256.slice(0, 8)})`],
    ),
    ...((report.excluded ?? []).length > 0 ? ([['Excluded', report.excluded.join(', ')]] as [string, string][]) : []),
    ...((report.unscored ?? []).length > 0 ? ([['Unscored', report.unscored.join(', ')]] as [string, string][]) : []),
  ]

  return (
    <Section landmark title="Report details">
      <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {items.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-[13px] text-muted-foreground">{label}</dt>
            <dd className="wrap-anywhere text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
    </Section>
  )
}
