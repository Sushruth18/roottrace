/** An item's raw values (DESIGN.md, "Raw item"): key and value, a diff for a change, tables for series, spans and versions. */

import { ScrollBox } from '@/components/layout/ScrollBox'
import { capitalize, humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { EvidenceType } from '@/types/api'

type Fields = Record<string, unknown>

const isFields = (value: unknown): value is Fields =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const show = (value: unknown): string =>
  value === null || value === undefined
    ? 'none'
    : isFields(value)
      ? Object.entries(value)
          .map(([key, inner]) => `${key}: ${show(inner)}`)
          .join(', ')
      : Array.isArray(value)
        ? value.map(show).join(', ')
        : String(value)

const MONO = 'font-mono text-[13px] wrap-anywhere'

interface TableProps {
  /** Names the scroll box when the table is wider than the drawer. */
  label: string
  head: string[]
  rows: unknown[][]
  error?: number[]
  /** How many leading columns keep each value on one line. */
  nowrap?: number
}

function Table({ label, head, rows, error, nowrap = 0 }: TableProps) {
  return (
    // A table too wide for the drawer scrolls inside its own box.
    <ScrollBox label={label}>
      <table className="w-full border-collapse text-sm font-stretch-[92%]">
        <thead>
          <tr>
            {head.map((label, i) => (
              <th
                key={i}
                scope="col"
                className="border-b-[1.5px] border-line-strong pr-3 pb-1.5 text-left text-[13px] font-bold text-ink-muted"
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className={cn(error?.includes(i) && 'font-bold text-critical-text')}>
              {row.map((value, j) => (
                <td
                  key={j}
                  translate="no"
                  className={cn(
                    'border-b border-line py-1.5 pr-3 align-top whitespace-pre-line',
                    MONO,
                    j < nowrap && 'whitespace-nowrap wrap-normal',
                  )}
                >
                  {isFields(value)
                    ? Object.entries(value)
                        .map(([key, inner]) => `${key}: ${show(inner)}`)
                        .join('\n')
                    : show(value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </ScrollBox>
  )
}

/** [time, value] or [time, value, value]; with two values the unit ("ratio | ms") names them. */
function pointsHead(rows: unknown[][], unit: unknown): string[] {
  const values = Math.max(1, ...rows.map((row) => row.length - 1))
  const units = typeof unit === 'string' ? unit.split('|').map((part) => part.trim()) : []
  return [
    'Time',
    ...Array.from({ length: values }, (_, i) => (values > 1 && units[i]) || 'Value'),
  ]
}

function Value({ name, value, unit }: { name: string; value: unknown; unit: unknown }) {
  // [service, operation, status, attributes]
  if (name === 'spans' && Array.isArray(value) && value.every(Array.isArray)) {
    // The backend adds error: true when the status shown does not say so.
    const failed = value.flatMap(([, , status, attrs], i) =>
      status === 'error' || Number(status) >= 500 || (isFields(attrs) && attrs.error === true)
        ? [i]
        : [],
    )
    const head = ['Service', 'Span', 'Status', 'Attributes']
    return <Table label="Spans" head={head} rows={value} error={failed} nowrap={3} />
  }
  if (name === 'points' && Array.isArray(value) && value.every(Array.isArray)) {
    return <Table label="Values" head={pointsHead(value, unit)} rows={value} />
  }
  if (Array.isArray(value) && value.some(isFields)) {
    return (
      <ul className="flex flex-col gap-2 rounded-control bg-diff-bg px-3 py-2.5">
        {value.map((entry, i) => (
          <li key={i} translate="no" className={cn(MONO, 'whitespace-pre-wrap')}>
            {isFields(entry)
              ? Object.entries(entry)
                  .map(([key, inner]) => (key === 'line' ? show(inner) : `${key}: ${show(inner)}`))
                  .join('\n')
              : show(entry)}
          </li>
        ))}
      </ul>
    )
  }
  return (
    <span translate="no" className={MONO}>
      {show(value)}
    </span>
  )
}

/** Everything in the summary but its text. The live API nests the values under "data"; the mocks do not. */
export function EvidenceRaw({ type, summary }: { type: EvidenceType; summary: Fields }) {
  const { data, ...rest } = summary
  const all = Object.entries({ ...rest, ...(isFields(data) ? data : { data }) }).filter(
    ([key, value]) => key !== 'text' && value !== undefined,
  )
  if (all.length === 0) return <p className="text-sm text-ink-muted">No raw values.</p>

  // A version split: one set of figures per version. A version may lack a figure the others have.
  if (type === 'version_split' && all.every(([, value]) => isFields(value))) {
    const columns = [...new Set(all.flatMap(([, value]) => Object.keys(value as Fields)))]
    return (
      <Table
        label="Versions"
        head={['Version', ...columns.map((column) => capitalize(humanize(column)))]}
        rows={all.map(([version, value]) => [
          version,
          ...columns.map((column) => (value as Fields)[column]),
        ])}
      />
    )
  }

  const { from, to } = Object.fromEntries(all)
  const isChange = typeof from === 'string' && typeof to === 'string'
  const entries = isChange ? all.filter(([key]) => key !== 'from' && key !== 'to') : all

  const list = (
    <dl className="flex flex-col divide-y divide-line border-y border-line text-ink">
      {entries.map(([key, value]) => (
        <div key={key} className="flex min-w-0 flex-col gap-1 py-2">
          <dt className="text-[13px] text-ink-muted wrap-anywhere">{capitalize(humanize(key))}</dt>
          <dd className="min-w-0">
            <Value name={key} value={value} unit={Object.fromEntries(all).unit} />
          </dd>
        </div>
      ))}
    </dl>
  )

  return isChange ? (
    <>
      {list}
      <div translate="no" className={cn('rounded-control bg-diff-bg px-3 py-2.5 whitespace-pre-wrap', MONO)}>
        <del className="block text-diff-removed no-underline">- {from}</del>
        <ins className="block font-bold text-diff-added no-underline">+ {to}</ins>
      </div>
    </>
  ) : (
    list
  )
}
