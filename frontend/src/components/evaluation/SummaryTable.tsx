import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <CardTitle className="text-sm font-medium">Summary</CardTitle>
        <CardDescription>
          System accuracy, control abstention, citation grounding, latency, and cost.
        </CardDescription>
      </CardHeader>

      <CardContent className="flex flex-col gap-4">
        {summary.length === 0 ? (
          <p className="text-sm text-muted-foreground">No system summaries in this report.</p>
        ) : (
          <div className="rounded-lg border bg-background">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Metric</TableHead>
                  {summary.map((sys) => (
                    <TableHead key={sys.system}>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-foreground">{sys.system}</span>
                        {sys.models.map((m) => (
                          <Badge
                            key={m}
                            variant="outline"
                            className="border-ai/50 font-mono text-xs text-ai"
                          >
                            {m}
                          </Badge>
                        ))}
                      </div>
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">Top-1 (test)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCount(sys.top1.test)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">Top-1 (dev)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCount(sys.top1.dev)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">Top-1 (all)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-primary">
                      {formatCount(sys.top1.all)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">Service Top-1 (all)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCount(sys.service_top1.all)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">Top-3 (all)</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCount(sys.top3.all)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    Control C1 (no cause)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCount(sys.no_cause_correct)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    Control C2 (coincidental ok)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCount(sys.coincidental_ok)}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">False positives</TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {sys.false_positives.total === 0
                        ? '—'
                        : `${sys.false_positives.count} of ${sys.false_positives.total} (unanswered: ${sys.false_positives.unanswered})`}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    Citations (cited / invented / shown)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {sys.citations.cited} / {sys.citations.invented} /{' '}
                      {sys.citations.shown_invented ?? '—'} (dropped:{' '}
                      {sys.citations.dropped_anywhere ?? '—'})
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    Latency (median / max)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {sys.latency_s
                        ? `${sys.latency_s.median.toFixed(2)}s / ${sys.latency_s.max.toFixed(2)}s`
                        : '—'}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    Mean tokens (in / out / think)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-muted-foreground">
                      {sys.tokens.input ? Math.round(sys.tokens.input.mean) : '—'} /{' '}
                      {sys.tokens.output ? Math.round(sys.tokens.output.mean) : '—'} /{' '}
                      {sys.tokens.thinking ? Math.round(sys.tokens.thinking.mean) : '—'}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    Cost USD (total / mean)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-foreground">
                      {formatCost(sys.cost_usd.total)} /{' '}
                      {formatCost(sys.cost_usd.stats?.mean ?? null)}
                      {sys.cost_usd.unknown > 0 ? ` (${sys.cost_usd.unknown} unknown)` : ''}
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow>
                  <TableCell className="text-xs text-muted-foreground">
                    API (calls / failed / degraded / blocked)
                  </TableCell>
                  {summary.map((sys) => (
                    <TableCell key={sys.system} className="font-mono text-xs text-muted-foreground">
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
          <div className="flex flex-wrap items-center gap-4 rounded-lg border bg-background px-4 py-2 text-xs">
            <span className="font-medium text-muted-foreground">Human citation sample:</span>
            <span className="font-mono text-foreground">
              {citationGrades.graded} of {citationGrades.sampled} graded
            </span>
            <Badge variant="outline" className="border-primary/40 font-mono text-xs text-primary">
              supports: {citationGrades.supports}
            </Badge>
            <Badge variant="outline" className="border-warning/50 font-mono text-xs text-warning">
              partly: {citationGrades.partly}
            </Badge>
            <Badge variant="outline" className="border-critical/50 font-mono text-xs text-critical">
              does not support: {citationGrades.does_not_support}
            </Badge>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
