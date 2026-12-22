import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Section, StateNote } from '@/components/layout/Section'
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
import { formatInt, systemLabel } from '@/lib/evalView'
import { cn } from '@/lib/utils'
import type { EvalRun, EvalRunSplit, EvalRunStatus } from '@/types/api'

const STATUS_STYLES: Record<EvalRunStatus, string> = {
  answered: 'border-line-strong text-foreground',
  degraded: 'border-warning text-warning',
  failed: 'border-critical text-critical',
  not_run_quota: 'border-dashed border-warning text-warning',
  missing: 'border-line-strong text-muted-foreground',
}

function formatOutcome(run: EvalRun): { label: string; style: string } {
  if (run.split === 'unscored' || run.kind === 'unscored') {
    return { label: 'Unscored', style: 'border-line-strong text-muted-foreground' }
  }
  if (run.kind === 'no_cause') {
    if (run.control_correct === true) {
      return { label: 'Control correct', style: 'border-primary text-primary' }
    }
    if (run.false_positive === true) {
      return { label: 'False positive', style: 'border-critical text-critical' }
    }
    return { label: 'Unanswered', style: 'border-warning text-warning' }
  }
  if (run.correct_top1 === true) {
    return { label: 'Top-1', style: 'border-primary text-primary' }
  }
  if (run.in_top3 === true) {
    return { label: 'Top-3', style: 'border-warning text-warning' }
  }
  return { label: 'Miss', style: 'border-critical text-critical' }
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
  // With more than one attempt per run (k > 1) a row is an attempt: say which, and count runs apart.
  const attempts = runs.some((run) => run.repetition > 1)
  const distinct = new Set(filtered.map((run) => `${run.system}\u0000${run.run_id}`)).size
  const title = attempts
    ? `Runs (${distinct} ${distinct === 1 ? 'run' : 'runs'}, ${filtered.length} ${filtered.length === 1 ? 'attempt' : 'attempts'})`
    : `Runs (${filtered.length})`

  return (
    <Section
      title={title}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Select value={systemFilter} onValueChange={setSystemFilter}>
            <SelectTrigger aria-label="Filter runs by system" className="w-52 max-w-full">
              <SelectValue placeholder="All systems" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All systems</SelectItem>
              {systems.map((sys) => (
                <SelectItem key={sys} value={sys}>
                  {systemLabel(sys)}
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
              <SelectItem value="not_run_quota">not run (quota)</SelectItem>
              <SelectItem value="missing">missing</SelectItem>
            </SelectContent>
          </Select>
        </div>
      }
    >
        {filtered.length === 0 ? (
          <StateNote>No runs match these filters.</StateNote>
        ) : (
          <div>
            <Table scrollLabel="Evaluation runs">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Run ID</TableHead>
                  <TableHead>System</TableHead>
                  <TableHead>Split</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Truth</TableHead>
                  <TableHead>Answer</TableHead>
                  <TableHead>Outcome</TableHead>
                  <TableHead>Citations cited</TableHead>
                  <TableHead>Citations invented</TableHead>
                  <TableHead>Input tokens</TableHead>
                  <TableHead>Output tokens</TableHead>
                  <TableHead>Cost</TableHead>
                  <TableHead>Latency</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filtered.map((run) => {
                  const outcome = formatOutcome(run)
                  return (
                    <TableRow key={`${run.run_id}-${run.system}-${run.repetition}`}>
                      <TableCell className="text-sm text-primary">
                        {run.run_id}
                        {attempts ? (
                          <span className="block text-[13px] text-muted-foreground">attempt {run.repetition}</span>
                        ) : null}
                      </TableCell>
                      <TableCell translate="no" className="text-sm text-foreground">
                        {systemLabel(run.system)}
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">{run.split}</TableCell>
                      <TableCell>
                        <Badge variant="outline" className={STATUS_STYLES[run.status]}>
                          {run.status === 'not_run_quota' ? 'not run (quota)' : run.status}
                        </Badge>
                      </TableCell>
                      <TableCell translate="no" className="text-sm text-muted-foreground">
                        {run.truth
                          ? `${run.truth.service ?? 'none'} / ${run.truth.categories.join(', ')}`
                          : '—'}
                      </TableCell>
                      <TableCell translate="no" className="text-sm text-foreground">
                        {run.rule_based
                          ? `${run.rule_based} (rule-based, not scored)`
                          : run.answer
                            ? `${run.answer.service} / ${run.answer.category} (${run.answer.level})`
                            : '—'}
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline" className={cn(outcome.style)}>
                          {outcome.label}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">{run.cited}</TableCell>
                      <TableCell className="text-sm text-muted-foreground">{run.invented}</TableCell>
                      <TableCell className="text-sm text-muted-foreground">
                        {run.tokens_input === null ? '—' : formatInt(run.tokens_input)}
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">
                        {run.tokens_output === null ? '—' : formatInt(run.tokens_output)}
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">
                        {run.cost_usd !== null ? `$${run.cost_usd.toFixed(4)}` : 'unknown'}
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">
                        {run.latency_s !== null ? `${run.latency_s.toFixed(1)} s` : '—'}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        )}
    </Section>
  )
}
