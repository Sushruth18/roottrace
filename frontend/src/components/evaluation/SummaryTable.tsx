import { Section } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import type { EvalCitationGrades, EvalCount, EvalSystemSummary } from '@/types/api'

function formatCount(c: EvalCount): string {
  if (c.total === 0) return '—'
  const pct = Math.round((c.correct / c.total) * 100)
  return `${c.correct} of ${c.total} (${pct}%)`
}

function formatCost(value: number | null): string {
  if (value === null || value === undefined) return 'unknown'
  return `$${value.toFixed(4)}`
}

interface SummaryTableProps {
  summary: EvalSystemSummary[]
  citationGrades: EvalCitationGrades | null
}

export function SummaryTable({ summary, citationGrades }: SummaryTableProps) {
  return (
    <Section title="Summary">
        {summary.length === 0 ? (
          <p className="text-sm text-muted-foreground">No system summaries in this report.</p>
        ) : (
          <div>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Metric</TableHead>
                  {summary.map((sys) => (
                    <TableHead key={sys.system}>
                      <div className="flex flex-col py-1">
                        <span className="text-sm font-bold text-foreground">{sys.system}</span>
                        {sys.models.length > 0 ? (
                          <span className="text-xs text-muted-foreground">
                            {sys.models.join(', ')}
                          </span>
                        ) : null}
                      </div>
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">Top-1 (test)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCount(sys.top1.test)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">Top-1 (dev)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCount(sys.top1.dev)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">Top-1 (all)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm font-bold text-foreground">
                      {formatCount(sys.top1.all)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">Service Top-1 (all)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCount(sys.service_top1.all)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">Top-3 (all)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCount(sys.top3.all)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    Control C1 (no cause)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCount(sys.no_cause_correct)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    Control C2 (coincidental ok)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCount(sys.coincidental_ok)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">False positives</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {sys.false_positives.total === 0
                        ? '—'
                        : `${sys.false_positives.count} of ${sys.false_positives.total} (unanswered: ${sys.false_positives.unanswered})`}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    Citations (cited / invented / shown)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {sys.citations.cited} / {sys.citations.invented} /{' '}
                      {sys.citations.shown_invented ?? '—'} (dropped:{' '}
                      {sys.citations.dropped_anywhere ?? '—'})
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    Latency (median / max)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {sys.latency_s
                        ? `${sys.latency_s.median.toFixed(2)} s / ${sys.latency_s.max.toFixed(2)} s`
                        : '—'}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    Mean tokens (in / out / think)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-muted-foreground">
                      {sys.tokens.input ? Math.round(sys.tokens.input.mean) : '—'} /{' '}
                      {sys.tokens.output ? Math.round(sys.tokens.output.mean) : '—'} /{' '}
                      {sys.tokens.thinking ? Math.round(sys.tokens.thinking.mean) : '—'}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    Cost USD (total / mean)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-foreground">
                      {formatCost(sys.cost_usd.total)} /{' '}
                      {formatCost(sys.cost_usd.stats?.mean ?? null)}
                      {sys.cost_usd.unknown > 0 ? ` (${sys.cost_usd.unknown} unknown)` : ''}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-sm text-muted-foreground">
                    API (calls / failed / degraded / blocked)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="text-sm text-muted-foreground">
                      {sys.api.calls} / {sys.api.failed_calls} / {sys.api.degraded} /{' '}
                      {sys.api.blocked}
                    </TableCell>
                  ))}
                </TableRow>
              </TableBody>
            </Table>
          </div>
        )}

        {citationGrades ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">
              Human check of sampled citations, {citationGrades.graded} of{' '}
              {citationGrades.sampled} graded:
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
