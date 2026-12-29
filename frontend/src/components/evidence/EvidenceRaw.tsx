/** An item's raw values (DESIGN.md, "Raw data"): key and value, a diff for a change, tables for series, spans and versions.
 *  Timestamp fields are shown in IST, with the recorded UTC value as the hover text. Everything else, such as log
 *  lines, messages, IDs and commit text, is shown exactly as recorded. */

import { Fragment, type ReactNode } from 'react'

import { ScrollBox } from '@/components/layout/ScrollBox'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDateTime, istTimesInText } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { EvidenceType } from '@/types/api'

type Fields = Record<string, unknown>

const isFields = (value: unknown): value is Fields =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/** The fields that hold a timestamp (backend/app/ai/evidence_pack.py). Only these are converted. */
const TIME_FIELDS: ReadonlySet<string> = new Set([
  'at', 'onset', 'first_seen', 'last_seen', 'first_at', 'last_at', 'ts_start', 'ts_end', 'restartedAt',
])

const TIMESTAMP = /^\d{4}-\d{2}-\d{2}T/
const CLOCK = /^([01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?Z?$/

const isTimestamp = (value: unknown): value is string =>
  typeof value === 'string' && TIMESTAMP.test(value) && !Number.isNaN(Date.parse(value))

/** A recorded time in IST. A missing or unreadable one is "not recorded". */
function Time({ value }: { value: unknown }) {
  return isTimestamp(value) ? <span title={value}>{formatIstDateTime(value)}</span> : 'not recorded'
}

/**
 * The time column of a series. The backend records a point as "HH:MM" in UTC, in order, and the item's start
 * is its first point: that gives the day, and a clock that goes back is the next day. With no start the day
 * is unknown, so only the clock is shown.
 */
function pointTimes(recorded: unknown[], start: string | null | undefined): ReactNode[] {
  const first = isTimestamp(start) ? new Date(start).toISOString() : null
  let day = first?.slice(0, 10)
  let previous = first?.slice(11, 16) ?? ''
  return recorded.map((value) => {
    if (typeof value !== 'string' || !CLOCK.test(value)) return <Time value={value} />
    const clock = value.replace('Z', '')
    const title = `${clock} UTC`
    if (!day) return <span title={title}>{istTimesInText(`${clock}Z`)}</span>
    if (clock.slice(0, 5) < previous) day = new Date(Date.parse(day) + 86_400_000).toISOString().slice(0, 10)
    previous = clock.slice(0, 5)
    return <span title={title}>{formatIstDateTime(`${day}T${clock}Z`)}</span>
  })
}

/** A value hidden by the backend is not a time, whatever its field. */
const isHidden = (value: unknown) => typeof value === 'string' && value.startsWith('[REDACTED')

const isFilled = (value: unknown): value is Fields => isFields(value) && Object.keys(value).length > 0

/** A value as recorded, except that a timestamp field is shown in IST. */
function show(value: unknown, name?: string): ReactNode {
  const isTime = name !== undefined && TIME_FIELDS.has(name)
  // A changed setting holds its values under from and to: they are what the setting's name says.
  if (isFilled(value)) return pairs(value, ', ', isTime ? name : undefined)
  if (isTime && !isHidden(value)) return <Time value={value} />
  if (value === null || value === undefined) return 'none'
  if (Array.isArray(value)) {
    return value.map((inner, i) => (
      <Fragment key={i}>
        {i > 0 ? ', ' : ''}
        {show(inner)}
      </Fragment>
    ))
  }
  return isFields(value) ? '' : String(value)
}

/** "key: value" for each field; a log line stands without its key. */
function pairs(fields: Fields, separator: string, name?: string): ReactNode {
  return Object.entries(fields).map(([key, inner], i) => (
    <Fragment key={key}>
      {i > 0 ? separator : ''}
      {key === 'line' && separator === '\n' ? '' : `${key}: `}
      {show(inner, name ?? key)}
    </Fragment>
  ))
}

/** A table cell: the fields of an object each on their own line. */
const cell = (value: unknown, name?: string): ReactNode => (isFields(value) ? pairs(value, '\n') : show(value, name))

const MONO = 'font-mono text-[13px] wrap-anywhere'

interface TableProps {
  /** Names the scroll box when the table is wider than the drawer. */
  label: string
  head: string[]
  rows: ReactNode[][]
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
                  {value}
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

interface ValueProps {
  name: string
  value: unknown
  unit: unknown
  start: string | null | undefined
}

function Value({ name, value, unit, start }: ValueProps) {
  // [service, operation, status, attributes]
  if (name === 'spans' && Array.isArray(value) && value.every(Array.isArray)) {
    // The backend adds error: true when the status shown does not say so.
    const failed = value.flatMap(([, , status, attrs], i) =>
      status === 'error' || Number(status) >= 500 || (isFields(attrs) && attrs.error === true)
        ? [i]
        : [],
    )
    const head = ['Service', 'Span', 'Status', 'Attributes']
    return <Table label="Spans" head={head} rows={value.map((row) => row.map((entry: unknown) => cell(entry)))} error={failed} nowrap={3} />
  }
  if (name === 'points' && Array.isArray(value) && value.every(Array.isArray)) {
    const times = pointTimes(value.map(([time]) => time), start)
    const rows = value.map(([, ...values], i) => [times[i], ...values.map((entry: unknown) => cell(entry))])
    return <Table label="Values" head={pointsHead(value, unit)} rows={rows} nowrap={1} />
  }
  if (Array.isArray(value) && value.some(isFields)) {
    return (
      <ul className="flex flex-col gap-2 rounded-control bg-diff-bg px-3 py-2.5">
        {value.map((entry, i) => (
          <li key={i} translate="no" className={cn(MONO, 'whitespace-pre-wrap')}>
            {cell(entry)}
          </li>
        ))}
      </ul>
    )
  }
  return (
    <span translate="no" className={MONO}>
      {show(value, name)}
    </span>
  )
}

type Row = [label: string, name: string, value: unknown]

function Rows({ rows, unit, start }: { rows: Row[]; unit?: unknown; start: string | null | undefined }) {
  return (
    <dl className="flex flex-col divide-y divide-line border-y border-line text-ink">
      {rows.map(([label, name, value]) => (
        <div key={label} className="flex min-w-0 flex-col gap-1 py-2">
          <dt className="text-[13px] text-ink-muted wrap-anywhere">{label}</dt>
          <dd className="min-w-0">
            <Value name={name} value={value} unit={unit} start={start} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

interface EvidenceRawProps {
  type: EvidenceType
  summary: Fields
  /** The item's own start and end. Null when not recorded; undefined shows no row for it. */
  start?: string | null
  end?: string | null
}

/** The item's times, then everything in the summary but its text. The live API nests the values under "data". */
export function EvidenceRaw({ type, summary, start, end }: EvidenceRawProps) {
  const { data, ...rest } = summary
  const all = Object.entries({ ...rest, ...(isFields(data) ? data : { data }) }).filter(
    ([key, value]) => key !== 'text' && value !== undefined,
  )
  const times = Object.entries({ 'Start time': start, 'End time': end })
    .filter(([, value]) => value !== undefined)
    .map(([label, value]): Row => [label, 'ts_start', value])
  const none = <p className="text-sm text-ink-muted">No raw values.</p>
  if (all.length === 0) {
    return times.length === 0 ? (
      none
    ) : (
      <>
        <Rows rows={times} start={start} />
        {none}
      </>
    )
  }

  // A version split: one set of figures per version. A version may lack a figure the others have.
  if (type === 'version_split' && all.every(([, value]) => isFields(value))) {
    const columns = [...new Set(all.flatMap(([, value]) => Object.keys(value as Fields)))]
    const table = (
      <Table
        label="Versions"
        head={['Version', ...columns.map((column) => capitalize(humanize(column)))]}
        rows={all.map(([version, value]) => [
          version,
          ...columns.map((column) => cell((value as Fields)[column], column)),
        ])}
      />
    )
    return (
      <>
        {times.length > 0 ? <Rows rows={times} start={start} /> : null}
        {table}
      </>
    )
  }

  const { from, to } = Object.fromEntries(all)
  const isChange = typeof from === 'string' && typeof to === 'string'
  const entries = isChange ? all.filter(([key]) => key !== 'from' && key !== 'to') : all

  const list = (
    <Rows
      rows={[...times, ...entries.map(([key, value]): Row => [capitalize(humanize(key)), key, value])]}
      unit={Object.fromEntries(all).unit}
      start={start}
    />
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
