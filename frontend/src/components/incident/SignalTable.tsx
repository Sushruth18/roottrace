/**
 * One group of Signals rows, with the columns that kind of evidence has. Values come from the item's own
 * fields (lib/signalFacts.ts); one the item does not carry is a dash. The ID is a real button, as in the
 * Diagnosis evidence table; a click on the rest of the row does the same for the mouse.
 */

import type { ReactNode } from 'react'

import {
  StreetTable,
  StreetTableBody,
  StreetTableCell,
  StreetTableHead,
  StreetTableHeader,
  StreetTableRow,
} from '@/components/street/StreetTable'
import { formatLogCount, type LogCap } from '@/lib/logCap'
import { DRAWER_ID, type SelectEvidence } from '@/lib/openEvidence'
import { isPlainRowClick } from '@/lib/rowClick'
import type { Rank1Role, SignalGroup } from '@/lib/signals'
import {
  changeFacts,
  formatDuration,
  formatMetricValue,
  formatNumber,
  k8sFacts,
  logFacts,
  metricFacts,
  traceFacts,
  versionFacts,
} from '@/lib/signalFacts'
import { capitalize } from '@/lib/statusStyles'
import { formatIstClock, formatIstWindow } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { EvidenceItem, EvidenceType } from '@/types/api'

interface Column {
  head: string
  /** Numbers line up on the right. */
  numeric?: boolean
  mono?: boolean
  /** Takes the spare width, and wraps. */
  grow?: boolean
  render: (item: EvidenceItem, context: RenderContext) => ReactNode
}

/** What a cell may need besides its own item. */
interface RenderContext {
  /** Set when the investigation says its error log lines were capped. */
  logCap: LogCap | null
}

const NONE = <span className="text-ink-muted">—</span>
const orNone = (value: ReactNode | undefined | null) => (value === undefined || value === null || value === '' ? NONE : value)
const clock = (iso: string | undefined) => (iso ? formatIstClock(iso) : undefined)

/** A server error is the one thing in a trace row that is red, as in the drawer's span table. */
const isError = (status: string | number | undefined) => status === 'error' || Number(status) >= 500

const COLUMNS: Record<EvidenceType, Column[]> = {
  change: [
    { head: 'At (IST)', render: (item) => orNone(formatIstWindow(item.ts_start, item.ts_end)) },
    {
      head: 'Change',
      grow: true,
      render: (item) => {
        const { object, kind, from, to, commit } = changeFacts(item)
        return (
          <>
            <span className="block">{orNone([object, kind].filter(Boolean).join(', '))}</span>
            {from || to ? (
              <span translate="no" className="block font-mono text-[13px] wrap-anywhere text-ink-muted">
                {from ?? 'none'} to {to ?? 'none'}
              </span>
            ) : null}
            {commit ? (
              <span translate="no" className="block font-mono text-[13px] wrap-anywhere text-ink-muted">
                {commit}
              </span>
            ) : null}
          </>
        )
      },
    },
    { head: 'Revision', numeric: true, render: (item) => orNone(changeFacts(item).revision) },
  ],

  version_split: [
    { head: 'Window (IST)', render: (item) => orNone(formatIstWindow(item.ts_start, item.ts_end)) },
    {
      head: 'Versions',
      grow: true,
      render: (item) => {
        const versions = versionFacts(item)
        if (versions.length === 0) return NONE
        return (
          <ul className="flex flex-col gap-0.5">
            {versions.map(({ version, requests, ratio5xx }) => (
              <li key={version} className="flex flex-wrap gap-x-3">
                <b translate="no" className="min-w-14 font-mono text-[13px]">
                  {version}
                </b>
                <span>{ratio5xx === undefined ? 'no 5xx figure' : `${formatMetricValue(ratio5xx, 'ratio')} 5xx`}</span>
                {requests === undefined ? null : (
                  <span className="text-ink-muted">{formatNumber(requests)} requests</span>
                )}
              </li>
            ))}
          </ul>
        )
      },
    },
  ],

  log_cluster: [
    {
      head: 'Template',
      grow: true,
      mono: true,
      render: (item) => {
        const { template } = logFacts(item)
        return orNone(template ?? item.summary.text)
      },
    },
    { head: 'Level', render: (item) => orNone(logFacts(item).level) },
    {
      head: 'Count',
      numeric: true,
      render: (item, { logCap }) => orNone(formatLogCount(logFacts(item).count, item.service, logCap)),
    },
    { head: 'Before', numeric: true, render: (item) => orNone(fmt(logFacts(item).before)) },
    { head: 'First seen', render: (item) => orNone(clock(logFacts(item).firstSeen)) },
  ],

  metric: [
    { head: 'Metric', grow: true, render: (item) => orNone(metricFacts(item).name ?? item.summary.text) },
    {
      head: 'Baseline',
      numeric: true,
      render: (item) => {
        const { baseline, unit } = metricFacts(item)
        return orNone(baseline === undefined ? undefined : formatMetricValue(baseline, unit))
      },
    },
    {
      head: 'Peak',
      numeric: true,
      render: (item) => {
        const { peak, unit } = metricFacts(item)
        return orNone(peak === undefined ? undefined : formatMetricValue(peak, unit))
      },
    },
    { head: 'Onset', render: (item) => orNone(clock(metricFacts(item).onset)) },
    { head: 'z', numeric: true, render: (item) => orNone(fmt(metricFacts(item).z, 1)) },
  ],

  trace: [
    { head: 'Request', grow: true, mono: true, render: (item) => orNone(traceFacts(item).request ?? item.summary.text) },
    {
      head: 'Status',
      render: (item) => {
        const { status } = traceFacts(item)
        return status === undefined ? NONE : (
          <span className={cn(isError(status) && 'font-bold text-critical-text')}>{status}</span>
        )
      },
    },
    {
      head: 'Duration',
      numeric: true,
      render: (item) => {
        const { durationMs } = traceFacts(item)
        return orNone(durationMs === undefined ? undefined : formatDuration(durationMs))
      },
    },
    { head: 'Error origin', mono: true, render: (item) => orNone(traceFacts(item).errorOrigin) },
    { head: 'Kind', render: (item) => orNone(traceFacts(item).kind && capitalize(traceFacts(item).kind!)) },
  ],

  k8s_event: [
    { head: 'Object', mono: true, render: (item) => orNone(k8sFacts(item).object) },
    { head: 'Count', numeric: true, render: (item) => orNone(fmt(k8sFacts(item).count)) },
    { head: 'Last seen', render: (item) => orNone(clock(k8sFacts(item).lastAt)) },
    { head: 'Message', grow: true, render: (item) => orNone(k8sFacts(item).message ?? item.summary.text) },
  ],
}

function fmt(value: number | undefined, digits = 0) {
  return value === undefined ? undefined : formatNumber(value, digits)
}

const ROLES: Record<Rank1Role, { label: string; className: string }> = {
  supports: { label: 'Supports', className: 'font-bold text-ink' },
  contradicts: { label: 'Against', className: 'font-bold text-critical-text' },
  both: { label: 'Supports, against', className: 'font-bold text-critical-text' },
}

interface SignalTableProps {
  group: SignalGroup
  roles: ReadonlyMap<string, Rank1Role>
  /** The item open in the drawer. */
  openId: string | null
  onSelectEvidence: SelectEvidence
  /** The id of the element the group's button controls. */
  id: string
  /** From the investigation's data gaps; a log count at the limit reads "500+" only when this is set. */
  logCap?: LogCap | null
}

export function SignalTable({ group, roles, openId, onSelectEvidence, id, logCap = null }: SignalTableProps) {
  const columns = COLUMNS[group.type]
  const context: RenderContext = { logCap }

  return (
    <StreetTable id={id} aria-label={group.label}>
      <StreetTableHeader>
        <StreetTableRow className="hover:bg-transparent">
          <StreetTableHead className="min-[701px]:w-30">ID</StreetTableHead>
          <StreetTableHead className="min-[701px]:w-28">Service</StreetTableHead>
          {columns.map((column) => (
            <StreetTableHead key={column.head} className={cn(column.numeric && 'pr-9 text-right')}>
              {column.head}
            </StreetTableHead>
          ))}
          <StreetTableHead className="min-[701px]:w-36">Rank 1</StreetTableHead>
        </StreetTableRow>
      </StreetTableHeader>
      <StreetTableBody>
        {group.items.map((item) => {
          const isOpen = item.id === openId
          const role = roles.get(item.id)
          const open = (opener?: HTMLElement | null) =>
            onSelectEvidence(item.id, item.verification ?? undefined, opener ?? undefined)
          return (
            <StreetTableRow
              key={item.id}
              onClick={(event) => {
                // The row is not focusable; its ID button stands in as the opener.
                if (isPlainRowClick(event)) open(event.currentTarget.querySelector('button'))
              }}
              className={cn(
                'cursor-pointer max-[701px]:grid-cols-2! has-[button:focus-visible]:bg-current/5',
                isOpen && 'bg-link-tint hover:bg-link-tint',
              )}
            >
              <StreetTableCell className="whitespace-nowrap max-[701px]:-order-2">
                <button
                  type="button"
                  aria-expanded={isOpen}
                  aria-controls={isOpen ? DRAWER_ID : undefined}
                  onClick={(event) => open(event.currentTarget)}
                  translate="no"
                  className="inline-flex h-6 items-center rounded-chip font-mono text-[13px] font-medium text-link underline underline-offset-3 transition-[background-color] duration-[120ms] hover:bg-link-tint"
                >
                  {item.id}
                </button>
              </StreetTableCell>
              <StreetTableCell translate="no" className="font-bold text-ink max-[701px]:col-span-full">
                {item.service ?? NONE}
              </StreetTableCell>
              {columns.map((column) => {
                const value = column.render(item, context)
                return (
                  <StreetTableCell
                    key={column.head}
                    translate={column.mono ? 'no' : undefined}
                    data-label={column.grow ? undefined : column.head}
                    data-none={value === NONE ? '' : undefined}
                    className={cn(
                      'text-ink',
                      column.numeric && 'min-[701px]:pr-9 min-[701px]:text-right',
                      column.mono && 'font-mono text-[14px]',
                      column.grow ? 'wrap-anywhere max-[701px]:col-span-full min-[701px]:min-w-40' : 'min-[701px]:whitespace-nowrap',
                    )}
                  >
                    {value}
                  </StreetTableCell>
                )
              })}
              <StreetTableCell className={cn('whitespace-nowrap max-[701px]:-order-1', role && ROLES[role].className)}>
                {role ? ROLES[role].label : <span className="sr-only">Not cited</span>}
              </StreetTableCell>
            </StreetTableRow>
          )
        })}
      </StreetTableBody>
    </StreetTable>
  )
}
