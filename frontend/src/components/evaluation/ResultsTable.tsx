import { Fragment, type ReactNode } from 'react'

import { Section } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { formatCount, formatInt, ourSystemFirst, systemLabel } from '@/lib/evalView'
import type { EvalCitationGrades, EvalCount, EvalStats, EvalSystemSummary } from '@/types/api'

const NOT_REPORTED = 'not reported'
const NONE = '—'

const count = (c: EvalCount) => formatCount(c) ?? NONE
const stat = (s: EvalStats | null, pick: (s: EvalStats) => number, format: (n: number) => string) =>
  s ? format(pick(s)) : NOT_REPORTED
const seconds = (n: number) => `${n.toFixed(1)} s`
const dollars = (n: number | null | undefined) => (n === null || n === undefined ? 'unknown' : `$${n.toFixed(4)}`)

interface Row {
  label: string
  /** One cell per system. */
  cell: (s: EvalSystemSummary) => ReactNode
}

interface Group {
  title: string
  rows: Row[]
}

const GROUPS: Group[] = [
  {
    title: 'Right cause',
    rows: [
      { label: 'Top-1, test runs', cell: (s) => count(s.top1.test) },
      { label: 'Top-1, dev runs', cell: (s) => count(s.top1.dev) },
      { label: 'Top-1, all runs', cell: (s) => <b className="font-bold">{count(s.top1.all)}</b> },
      { label: 'Right service only, test runs', cell: (s) => count(s.service_top1.test) },
      { label: 'Right service only, dev runs', cell: (s) => count(s.service_top1.dev) },
      { label: 'Right service only, all runs', cell: (s) => count(s.service_top1.all) },
      { label: 'Top-3, test runs', cell: (s) => count(s.top3.test) },
      { label: 'Top-3, dev runs', cell: (s) => count(s.top3.dev) },
      { label: 'Top-3, all runs', cell: (s) => count(s.top3.all) },
    ],
  },
  {
    title: 'Control runs',
    rows: [
      { label: 'No-cause control answered correctly', cell: (s) => count(s.no_cause_correct) },
      { label: 'Harmless change left alone', cell: (s) => count(s.coincidental_ok) },
      {
        label: 'False positives on controls',
        cell: (s) =>
          s.false_positives.total === 0
            ? NONE
            : `${s.false_positives.count} of ${s.false_positives.total} (${Math.round((s.false_positives.count / s.false_positives.total) * 100)}%)`,
      },
      { label: 'Controls left unanswered', cell: (s) => s.false_positives.unanswered },
    ],
  },
  {
    title: 'Citations',
    rows: [
      { label: 'Citations given', cell: (s) => s.citations.cited },
      { label: 'Invented citations', cell: (s) => s.citations.invented },
      { label: 'Invented citations shown', cell: (s) => s.citations.shown_invented ?? 'not checked' },
      { label: 'Invented citations dropped by the check', cell: (s) => s.citations.dropped_anywhere ?? 'not checked' },
      { label: 'Citations checked by the system', cell: (s) => (s.citations.verified_system ? 'yes' : 'no') },
    ],
  },
  {
    title: 'Speed, tokens and cost',
    rows: [
      { label: 'Latency, median', cell: (s) => stat(s.latency_s, (x) => x.median, seconds) },
      { label: 'Latency, slowest run', cell: (s) => stat(s.latency_s, (x) => x.max, seconds) },
      { label: 'Input tokens per run, mean', cell: (s) => stat(s.tokens.input, (x) => x.mean, formatInt) },
      { label: 'Output tokens per run, mean', cell: (s) => stat(s.tokens.output, (x) => x.mean, formatInt) },
      { label: 'Thinking tokens per run, mean', cell: (s) => stat(s.tokens.thinking, (x) => x.mean, formatInt) },
      { label: 'Cost, total (USD)', cell: (s) => dollars(s.cost_usd.total) },
      { label: 'Cost per run, mean (USD)', cell: (s) => dollars(s.cost_usd.stats?.mean) },
      { label: 'Runs with unknown cost', cell: (s) => s.cost_usd.unknown },
    ],
  },
  {
    title: 'Calls to the model API',
    rows: [
      { label: 'API calls', cell: (s) => s.api.calls },
      { label: 'Failed API calls', cell: (s) => s.api.failed_calls },
      { label: 'Retries', cell: (s) => s.api.retries },
      { label: 'Calls blocked before sending', cell: (s) => s.api.blocked },
      { label: 'Degraded investigations', cell: (s) => s.api.degraded },
      { label: 'Failed runs', cell: (s) => s.api.failed_runs },
      { label: 'Runs not run (quota)', cell: (s) => s.api.not_run_quota },
      { label: 'Runs with no answer file', cell: (s) => s.api.missing },
      { label: 'Injected calls (not counted above)', cell: (s) => s.api.injected },
    ],
  },
]

interface ResultsTableProps {
  summary: EvalSystemSummary[]
  citationGrades: EvalCitationGrades | null
}

export function ResultsTable({ summary, citationGrades }: ResultsTableProps) {
  const systems = ourSystemFirst(summary)

  return (
    <Section title="Results by system" description="One number per row and system. Percentages are of runs with a known cause.">
      {systems.length === 0 ? (
        <p className="text-sm text-muted-foreground">No system summaries in this report.</p>
      ) : (
        <Table aria-label="Results by system">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead scope="col">Measure</TableHead>
              {systems.map((s) => (
                <TableHead key={s.system} scope="col" className="whitespace-normal">
                  <span className="block py-1">
                    <span className="block text-sm font-bold text-foreground" translate="no">
                      {systemLabel(s.system)}
                    </span>
                    {s.models.length > 0 ? (
                      <span className="block text-[13px] font-normal wrap-anywhere text-muted-foreground">{s.models.join(', ')}</span>
                    ) : null}
                  </span>
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          {GROUPS.map((group) => (
            <TableBody key={group.title}>
              <TableRow className="hover:bg-transparent">
                <TableHead scope="rowgroup" colSpan={systems.length + 1} className="h-auto pt-6 pb-2 text-sm font-bold text-foreground">
                  {group.title}
                </TableHead>
              </TableRow>
              {group.rows.map((row) => (
                <TableRow key={row.label}>
                  <TableHead scope="row" className="h-auto min-w-40 py-2 font-normal whitespace-normal text-muted-foreground">
                    {row.label}
                  </TableHead>
                  {systems.map((s) => (
                    <TableCell key={s.system} className="py-2 whitespace-normal text-foreground tabular-nums">
                      <Fragment>{row.cell(s)}</Fragment>
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          ))}
        </Table>
      )}

      {citationGrades ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">
            Human check of sampled citations, {citationGrades.graded} of {citationGrades.sampled} graded:
          </span>
          <Badge variant="outline" className="border-primary text-primary">
            {citationGrades.supports} support the claim
          </Badge>
          <Badge variant="outline" className="border-warning text-warning">
            {citationGrades.partly} partly
          </Badge>
          <Badge variant="outline" className="border-critical text-critical">
            {citationGrades.does_not_support} do not
          </Badge>
        </div>
      ) : null}
    </Section>
  )
}
