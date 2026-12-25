import type { ReactNode } from 'react'

import {
  StreetTable,
  StreetTableBody,
  StreetTableCell,
  StreetTableHead,
  StreetTableHeader,
  StreetTableRow,
} from '@/components/street/StreetTable'
import { columnName, formatCount, formatInt, namesNoCause, ourSystemFirst, OUR_SYSTEM } from '@/lib/evalView'
import { cn } from '@/lib/utils'
import type { EvalCount, EvalStats, EvalSystemSummary } from '@/types/api'

const NOT_REPORTED = 'not reported'
const NONE = '—'

const NOT_APPLICABLE = 'n/a'
/** A system that names a service and never a cause has no score here, which is not a score of 0. */
const NOT_JUDGED = 'not judged'

const count = (c: EvalCount | null) => (c ? (formatCount(c) ?? NONE) : NOT_APPLICABLE)
const cause = (s: EvalSystemSummary, c: EvalCount | null) => (c && namesNoCause(s) ? NOT_JUDGED : count(c))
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
      { label: 'Top-1, test runs', cell: (s) => cause(s, s.top1.test) },
      { label: 'Top-1, dev runs', cell: (s) => cause(s, s.top1.dev) },
      { label: 'Top-1, all runs', cell: (s) => cause(s, s.top1.all) },
      { label: 'Right service only, test runs', cell: (s) => count(s.service_top1.test) },
      { label: 'Right service only, dev runs', cell: (s) => count(s.service_top1.dev) },
      { label: 'Right service only, all runs', cell: (s) => count(s.service_top1.all) },
      { label: 'Top-3, test runs', cell: (s) => cause(s, s.top3.test) },
      { label: 'Top-3, dev runs', cell: (s) => cause(s, s.top3.dev) },
      { label: 'Top-3, all runs', cell: (s) => cause(s, s.top3.all) },
    ],
  },
  {
    title: 'Control runs',
    rows: [
      { label: 'No-cause control answered correctly', cell: (s) => cause(s, s.no_cause_correct) },
      { label: 'Harmless change left alone', cell: (s) => count(s.coincidental_ok) },
      {
        label: 'False positives on controls',
        cell: (s) =>
          s.false_positives === null
            ? NOT_APPLICABLE
            : namesNoCause(s)
              ? NOT_JUDGED
              : s.false_positives.total === 0
                ? NONE
                : `${s.false_positives.count} of ${s.false_positives.total} (${Math.round((s.false_positives.count / s.false_positives.total) * 100)}%)`,
      },
      {
        label: 'Controls left unanswered',
        cell: (s) =>
          s.false_positives === null ? NOT_APPLICABLE : namesNoCause(s) ? NOT_JUDGED : s.false_positives.unanswered,
      },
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

const dash = (text: string | null | undefined) => text ?? NONE
const outOf = (n: number, total: number) => (total > 0 ? `${n} of ${total}` : null)

/** The rows of the approved design, always shown. The same numbers are in the groups below, with percentages. */
const FIRST: Row[] = [
  { label: 'Right cause first', cell: (s) => (namesNoCause(s) ? 'Not judged' : dash(outOf(s.top1.all.correct, s.top1.all.total))) },
  { label: 'Right service, cause may differ', cell: (s) => dash(outOf(s.service_top1.all.correct, s.service_top1.all.total)) },
  { label: 'Made-up evidence shown', cell: (s) => s.citations.shown_invented ?? 'Not checked' },
  {
    label: 'Blamed something on a control run',
    cell: (s) =>
      s.false_positives === null
        ? NOT_APPLICABLE
        : namesNoCause(s)
          ? 'Not judged'
          : dash(outOf(s.false_positives.count, s.false_positives.total)),
  },
  { label: 'Input tokens per run, median', cell: (s) => (s.tokens.input ? formatInt(s.tokens.input.median) : 'Not reported') },
  { label: 'Cost per investigation, median', cell: (s) => (s.cost_usd.stats ? dollars(s.cost_usd.stats.median) : 'Unknown') },
]

/** Six numbers per system, and every other one on request. A column per system, ours first. */
export function ResultsTable({ summary, showAll }: { summary: EvalSystemSummary[]; showAll: boolean }) {
  const systems = ourSystemFirst(summary)
  if (systems.length === 0) return <p className="text-base">No system summaries in this report.</p>

  const row = ({ label, cell }: Row, big: boolean) => (
    <StreetTableRow key={label}>
      <StreetTableHead
        role="rowheader"
        scope="row"
        className={cn('py-3.5 align-top font-normal whitespace-normal', big ? 'text-[18px]' : 'py-2.5 text-base')}
      >
        {label}
      </StreetTableHead>
      {systems.map((s) => (
        <StreetTableCell
          key={s.system}
          data-label={columnName(s.system).name}
          className={cn('tabular-nums', big ? 'text-[18px]' : 'py-2.5 text-base', s.system === OUR_SYSTEM && 'font-bold')}
        >
          {cell(s)}
        </StreetTableCell>
      ))}
    </StreetTableRow>
  )

  return (
    <StreetTable aria-label="Results by system" data-facts="">
      <StreetTableHeader>
        <StreetTableRow className="hover:bg-transparent">
          <StreetTableHead scope="col" className="align-top">Measure</StreetTableHead>
          {systems.map((s) => {
            const { name, code } = columnName(s.system)
            return (
              <StreetTableHead key={s.system} scope="col" className="align-top whitespace-normal">
                <span translate="no">{name}</span>
                <span className="block font-normal wrap-anywhere">{[code, ...s.models].filter(Boolean).join(', ')}</span>
              </StreetTableHead>
            )
          })}
        </StreetTableRow>
      </StreetTableHeader>
      <StreetTableBody>{FIRST.map((r) => row(r, true))}</StreetTableBody>
      {showAll
        ? GROUPS.map((group) => (
            <StreetTableBody key={group.title}>
              <StreetTableRow className="hover:bg-transparent">
                <th
                  role="rowheader"
                  scope="rowgroup"
                  colSpan={systems.length + 1}
                  className="type-street-part pt-9 pb-2.5 text-left"
                >
                  {group.title}
                </th>
              </StreetTableRow>
              {group.rows.map((r) => row(r, false))}
            </StreetTableBody>
          ))
        : null}
    </StreetTable>
  )
}
