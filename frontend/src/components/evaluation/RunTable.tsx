import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { EvalSection } from '@/components/evaluation/EvalSection'
import { StateNote } from '@/components/layout/Section'
import {
  StreetTable,
  StreetTableBody,
  StreetTableCell,
  StreetTableHead,
  StreetTableHeader,
  StreetTableRow,
} from '@/components/street/StreetTable'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { formatInt, systemLabel } from '@/lib/evalView'
import { cn } from '@/lib/utils'
import type { EvalRun, EvalRunSplit, EvalRunStatus } from '@/types/api'

const FILTER = 'rounded-chip border-2 border-current bg-transparent text-base data-[size=default]:h-11.5'

const STATUS_STYLES: Record<EvalRunStatus, string> = {
  answered: 'border-line-strong text-ink',
  degraded: 'border-warning text-warning-text',
  failed: 'border-critical text-critical-text',
  not_run_quota: 'border-dashed border-warning text-warning-text',
  missing: 'border-line-strong text-ink-muted',
}

interface Outcome {
  label: string
  style: string
}

const NOT_JUDGED: Outcome = { label: 'Not judged', style: 'border-line-strong text-ink-muted' }

/** How the run ended: one badge for the cause, and one for the service where that is all the report judges. */
function outcomesOf(run: EvalRun): Outcome[] {
  // A system that names a service and never a cause has no verdict on the cause: neither right nor a miss.
  if (run.status === 'answered' && run.kind !== 'unscored' && run.correct_top1 === null && run.control_correct === null) {
    if (run.kind === 'no_cause') return [NOT_JUDGED]
    const right = run.answer !== null && run.answer.service === run.truth?.service
    return [
      NOT_JUDGED,
      right
        ? { label: 'Right service', style: 'border-primary text-primary' }
        : { label: 'Wrong service', style: 'border-critical text-critical-text' },
    ]
  }
  return [formatOutcome(run)]
}

function formatOutcome(run: EvalRun): Outcome {
  if (run.split === 'unscored' || run.kind === 'unscored') {
    return { label: 'Unscored', style: 'border-line-strong text-ink-muted' }
  }
  if (run.kind === 'no_cause') {
    if (run.control_correct === true) {
      return { label: 'Control correct', style: 'border-primary text-primary' }
    }
    if (run.false_positive === true) {
      return { label: 'False positive', style: 'border-critical text-critical-text' }
    }
    return { label: 'Unanswered', style: 'border-warning text-warning-text' }
  }
  if (run.correct_top1 === true) {
    return { label: 'Top-1', style: 'border-primary text-primary' }
  }
  if (run.in_top3 === true) {
    return { label: 'Top-3', style: 'border-warning text-warning-text' }
  }
  return { label: 'Miss', style: 'border-critical text-critical-text' }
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
    <EvalSection
      title={title}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Select value={systemFilter} onValueChange={setSystemFilter}>
            <SelectTrigger aria-label="Filter runs by system" className={cn(FILTER, 'w-60 max-w-full')}>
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
            <SelectTrigger aria-label="Filter runs by split" className={cn(FILTER, 'w-36')}>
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
            <SelectTrigger aria-label="Filter runs by status" className={cn(FILTER, 'w-44')}>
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
        {/* Always there, so what a filter leaves is announced. */}
        <div role="status">
          {filtered.length === 0 ? (
            <StateNote>No runs match these filters.</StateNote>
          ) : (
            <span className="sr-only">
              {filtered.length} of {runs.length} {attempts ? 'attempts' : 'runs'} shown.
            </span>
          )}
        </div>
        {filtered.length === 0 ? null : (
            <StreetTable scrollLabel="Evaluation runs" data-facts="2" className="run-table text-[15px]">
              <StreetTableHeader>
                <StreetTableRow className="hover:bg-transparent">
                  <StreetTableHead scope="col">Run ID</StreetTableHead>
                  <StreetTableHead scope="col">System</StreetTableHead>
                  <StreetTableHead scope="col">Split</StreetTableHead>
                  <StreetTableHead scope="col">Status</StreetTableHead>
                  <StreetTableHead scope="col">Truth</StreetTableHead>
                  <StreetTableHead scope="col">Answer</StreetTableHead>
                  <StreetTableHead scope="col">Outcome</StreetTableHead>
                  <StreetTableHead scope="col">Citations cited</StreetTableHead>
                  <StreetTableHead scope="col">Citations invented</StreetTableHead>
                  <StreetTableHead scope="col">Input tokens</StreetTableHead>
                  <StreetTableHead scope="col">Output tokens</StreetTableHead>
                  <StreetTableHead scope="col">Cost</StreetTableHead>
                  <StreetTableHead scope="col">Latency</StreetTableHead>
                </StreetTableRow>
              </StreetTableHeader>
              <StreetTableBody>
                {filtered.map((run) => {
                  return (
                    <StreetTableRow key={`${run.run_id}-${run.system}-${run.repetition}`}>
                      <StreetTableCell className="font-mono whitespace-nowrap">
                        {run.run_id}
                        {attempts ? (
                          <span className="block font-sans text-[14px]">attempt {run.repetition}</span>
                        ) : null}
                      </StreetTableCell>
                      <StreetTableCell data-label="System" translate="no">
                        {systemLabel(run.system)}
                      </StreetTableCell>
                      <StreetTableCell data-label="Split">{run.split}</StreetTableCell>
                      <StreetTableCell data-label="Status">
                        <Badge variant="outline" className={STATUS_STYLES[run.status]}>
                          {run.status === 'not_run_quota' ? 'not run (quota)' : run.status}
                        </Badge>
                      </StreetTableCell>
                      <StreetTableCell data-label="Truth" translate="no">
                        {run.truth
                          ? `${run.truth.service ?? 'none'} / ${run.truth.categories.join(', ')}`
                          : '—'}
                      </StreetTableCell>
                      <StreetTableCell data-label="Answer" translate="no">
                        {run.rule_based
                          ? `${run.rule_based} (rule-based, not scored)`
                          : run.answer
                            ? `${run.answer.service} / ${run.answer.category} (${run.answer.level})`
                            : '—'}
                      </StreetTableCell>
                      <StreetTableCell data-label="Outcome">
                        <span className="flex flex-wrap gap-1.5">
                          {outcomesOf(run).map(({ label, style }) => (
                            <Badge key={label} variant="outline" className={style}>
                              {label}
                            </Badge>
                          ))}
                        </span>
                      </StreetTableCell>
                      <StreetTableCell data-label="Citations cited">{run.cited}</StreetTableCell>
                      <StreetTableCell data-label="Citations invented">{run.invented}</StreetTableCell>
                      <StreetTableCell data-label="Input tokens">
                        {run.tokens_input === null ? '—' : formatInt(run.tokens_input)}
                      </StreetTableCell>
                      <StreetTableCell data-label="Output tokens">
                        {run.tokens_output === null ? '—' : formatInt(run.tokens_output)}
                      </StreetTableCell>
                      <StreetTableCell data-label="Cost">
                        {run.cost_usd !== null ? `$${run.cost_usd.toFixed(4)}` : 'unknown'}
                      </StreetTableCell>
                      <StreetTableCell data-label="Latency">
                        {run.latency_s !== null ? `${run.latency_s.toFixed(1)} s` : '—'}
                      </StreetTableCell>
                    </StreetTableRow>
                  )
                })}
              </StreetTableBody>
            </StreetTable>
        )}
    </EvalSection>
  )
}
