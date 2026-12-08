import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { EvalRun, EvalRunSplit, EvalRunStatus } from '@/types/api'

const STATUS_STYLES: Record<EvalRunStatus, string> = {
  answered: 'border-primary/40 text-primary',
  degraded: 'border-warning/50 bg-warning/10 text-warning',
  failed: 'border-critical/50 bg-critical/10 text-critical',
  not_run_quota: 'border-warning/50 text-warning',
  missing: 'border-border text-muted-foreground',
}

function formatOutcome(run: EvalRun): { label: string; style: string } {
  if (run.split === 'unscored' || run.kind === 'unscored') {
    return { label: 'unscored', style: 'border-border text-muted-foreground' }
  }
  if (run.kind === 'no_cause') {
    if (run.control_correct === true) {
      return { label: 'control ok', style: 'border-primary/50 bg-primary/10 text-primary' }
    }
    if (run.false_positive === true) {
      return { label: 'false positive', style: 'border-critical/50 bg-critical/10 text-critical' }
    }
    return { label: 'unanswered', style: 'border-warning/50 text-warning' }
  }
  if (run.correct_top1 === true) {
    return { label: 'top-1', style: 'border-primary/50 bg-primary/10 text-primary' }
  }
  if (run.in_top3 === true) {
    return { label: 'top-3', style: 'border-warning/50 bg-warning/10 text-warning' }
  }
  return { label: 'miss', style: 'border-critical/50 bg-critical/10 text-critical' }
}

export function RunTable({ runs }: { runs: EvalRun[] }) {
  const systems = Array.from(new Set(runs.map((r) => r.system)))
  const [systemFilter, setSystemFilter] = useState('all')
  const [splitFilter, setSplitFilter] = useState<'all' | EvalRunSplit>('all')
  const [statusFilter, setStatusFilter] = useState<'all' | EvalRunStatus>('all')

  const filtered = runs.filter((run) => {
    if (systemFilter !== 'all' && run.system !== systemFilter) return false
    if (splitFilter !== 'all' && run.split !== splitFilter) return false
    if (statusFilter !== 'all' && run.status !== statusFilter) return false
    return true
  })

  return (
    <Card className="gap-4">
      <CardHeader className="flex flex-wrap items-center justify-between gap-4 sm:flex-row">
        <div className="space-y-2">
          <CardTitle className="text-sm font-medium">Runs ({filtered.length})</CardTitle>
          <CardDescription>Every recorded run across systems and splits.</CardDescription>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select value={systemFilter} onValueChange={setSystemFilter}>
            <SelectTrigger aria-label="Filter runs by system" className="w-32">
              <SelectValue placeholder="All systems" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All systems</SelectItem>
              {systems.map((sys) => (
                <SelectItem key={sys} value={sys}>
                  {sys}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select
            value={splitFilter}
            onValueChange={(v) => setSplitFilter(v as 'all' | EvalRunSplit)}
          >
            <SelectTrigger aria-label="Filter runs by split" className="w-32">
              <SelectValue placeholder="All splits" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All splits</SelectItem>
              <SelectItem value="test">test</SelectItem>
              <SelectItem value="dev">dev</SelectItem>
              <SelectItem value="control">control</SelectItem>
              <SelectItem value="unscored">unscored</SelectItem>
            </SelectContent>
          </Select>

          <Select
            value={statusFilter}
            onValueChange={(v) => setStatusFilter(v as 'all' | EvalRunStatus)}
          >
            <SelectTrigger aria-label="Filter runs by status" className="w-36">
              <SelectValue placeholder="All statuses" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              <SelectItem value="answered">answered</SelectItem>
              <SelectItem value="degraded">degraded</SelectItem>
              <SelectItem value="failed">failed</SelectItem>
              <SelectItem value="not_run_quota">not_run_quota</SelectItem>
              <SelectItem value="missing">missing</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </CardHeader>

      <CardContent>
        {filtered.length === 0 ? (
          <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
            No runs match the selected filters.
          </div>
        ) : (
          <div className="rounded-lg border bg-background">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Run ID</TableHead>
                  <TableHead>Sys</TableHead>
                  <TableHead>Split</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Truth</TableHead>
                  <TableHead>Answer</TableHead>
                  <TableHead>Outcome</TableHead>
                  <TableHead>Citations</TableHead>
                  <TableHead>Tokens (in/out)</TableHead>
                  <TableHead>Cost / Latency</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filtered.map((run) => {
                  const outcome = formatOutcome(run)
                  return (
                    <TableRow key={`${run.run_id}-${run.system}-${run.repetition}`}>
                      <TableCell className="font-mono text-xs text-primary">{run.run_id}</TableCell>
                      <TableCell className="font-mono text-xs text-foreground">
                        {run.system}
                      </TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {run.split}
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant="outline"
                          className={cn('font-mono text-xs', STATUS_STYLES[run.status])}
                        >
                          {run.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {run.truth
                          ? `${run.truth.service ?? 'none'} / ${run.truth.categories.join(', ')}`
                          : '—'}
                      </TableCell>
                      <TableCell className="font-mono text-xs text-foreground">
                        {run.rule_based
                          ? `${run.rule_based} (rule-based, not scored)`
                          : run.answer
                            ? `${run.answer.service} / ${run.answer.category} (${run.answer.level})`
                            : '—'}
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline" className={cn('font-mono text-xs', outcome.style)}>
                          {outcome.label}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {run.cited} / {run.invented} inv
                      </TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {run.tokens_input ?? '—'} / {run.tokens_output ?? '—'}
                      </TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">
                        {run.cost_usd !== null ? `$${run.cost_usd.toFixed(4)}` : 'unknown'} ·{' '}
                        {run.latency_s !== null ? `${run.latency_s.toFixed(1)}s` : '—'}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
