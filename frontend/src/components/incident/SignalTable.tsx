/**
 * One group of Signals rows, with the columns that kind of evidence has. Values come from the item's own
 * fields (lib/signalFacts.ts); one the item does not carry is a dash. The ID is a real button, as in the
 * Diagnosis evidence table; a click on the rest of the row does the same for the mouse.
 */

import type { ReactNode } from 'react'

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { formatUtcWindow } from '@/lib/evidenceFormat'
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
import { cn } from '@/lib/utils'
import type { EvidenceItem, EvidenceType } from '@/types/api'

interface Column {
  head: string
  /** Numbers line up on the right. */
  numeric?: boolean
  /** Left out of a phone-width table, where there is no room. */
  wide?: boolean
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
const clock = (iso: string | undefined) => (iso ? formatUtcWindow(iso, null) : undefined)

/** A server error is the one thing in a trace row that is red, as in the drawer's span table. */
const isError = (status: string | number | undefined) => status === 'error' || Number(status) >= 500

const COLUMNS: Record<EvidenceType, Column[]> = {
  change: [
    { head: 'At (UTC)', render: (item) => orNone(formatUtcWindow(item.ts_start, item.ts_end)) },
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
    { head: 'Revision', numeric: true, wide: true, render: (item) => orNone(changeFacts(item).revision) },
  ],

  version_split: [
    { head: 'Window (UTC)', wide: true, render: (item) => orNone(formatUtcWindow(item.ts_start, item.ts_end)) },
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
    { head: 'Level', wide: true, render: (item) => orNone(logFacts(item).level) },
    {
      head: 'Count',
      numeric: true,
      render: (item, { logCap }) => orNone(formatLogCount(logFacts(item).count, item.service, logCap)),
    },
    { head: 'Before', numeric: true, wide: true, render: (item) => orNone(fmt(logFacts(item).before)) },
    { head: 'First seen', wide: true, render: (item) => orNone(clock(logFacts(item).firstSeen)) },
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
    { head: 'Onset', wide: true, render: (item) => orNone(clock(metricFacts(item).onset)) },
    { head: 'z', numeric: true, wide: true, render: (item) => orNone(fmt(metricFacts(item).z, 1)) },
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
    { head: 'Error origin', mono: true, wide: true, render: (item) => orNone(traceFacts(item).errorOrigin) },
    { head: 'Kind', wide: true, render: (item) => orNone(traceFacts(item).kind && capitalize(traceFacts(item).kind!)) },
  ],

  k8s_event: [
    { head: 'Object', mono: true, render: (item) => orNone(k8sFacts(item).object) },
    { head: 'Count', numeric: true, render: (item) => orNone(fmt(k8sFacts(item).count)) },
    { head: 'Last seen', wide: true, render: (item) => orNone(clock(k8sFacts(item).lastAt)) },
    { head: 'Message', grow: true, render: (item) => orNone(k8sFacts(item).message ?? item.summary.text) },
  ],
}

function fmt(value: number | undefined, digits = 0) {
  return value === undefined ? undefined : formatNumber(value, digits)
}

const ROLES: Record<Rank1Role, { label: string; className: string }> = {
  supports: { label: 'Supports', className: 'font-bold text-ink' },
  contradicts: { label: 'Contradicts', className: 'font-bold text-critical-text' },
  both: { label: 'Supports, contradicts', className: 'font-bold text-critical-text' },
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
  const wideOnly = (column: Column) => (column.wide ? 'max-sm:hidden' : undefined)

  return (
    <Table id={id} className="font-stretch-[92%]" aria-label={group.label}>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className="sm:w-32">ID</TableHead>
          <TableHead className="max-sm:hidden sm:w-28">Service</TableHead>
          {columns.map((column) => (
            <TableHead key={column.head} className={cn(column.numeric && 'text-right', wideOnly(column))}>
              {column.head}
            </TableHead>
          ))}
          <TableHead className="max-sm:hidden">Rank 1</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {group.items.map((item) => {
          const isOpen = item.id === openId
          const role = roles.get(item.id)
          const open = (opener?: HTMLElement | null) =>
            onSelectEvidence(item.id, item.verification ?? undefined, opener ?? undefined)
          return (
            <TableRow
              key={item.id}
              onClick={(event) => {
                // The row is not focusable; its ID button stands in as the opener.
                if (isPlainRowClick(event)) open(event.currentTarget.querySelector('button'))
              }}
              className={cn(
                'cursor-pointer has-[button:focus-visible]:bg-tile-2',
                isOpen && 'bg-link-tint hover:bg-link-tint',
              )}
            >
              <TableCell className="align-top">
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
                {/* The Service column is left out of a phone-width table; its value sits under the ID. */}
                <span translate="no" className="block text-[13px] text-ink-muted sm:hidden">
                  {item.service ?? 'no service'}
                </span>
                {role ? (
                  <span className={cn('block text-[13px] whitespace-normal sm:hidden', ROLES[role].className)}>Rank 1: {ROLES[role].label.toLowerCase()}</span>
                ) : null}
              </TableCell>
              <TableCell translate="no" className="align-top text-ink max-sm:hidden">
                {item.service ?? NONE}
              </TableCell>
              {columns.map((column) => (
                <TableCell
                  key={column.head}
                  translate={column.mono ? 'no' : undefined}
                  className={cn(
                    'align-top text-ink',
                    column.numeric && 'text-right',
                    column.mono && 'font-mono text-[13px]',
                    column.grow ? 'whitespace-normal wrap-anywhere sm:min-w-40' : 'whitespace-nowrap',
                    wideOnly(column),
                  )}
                >
                  {column.render(item, context)}
                  {column.grow ? <Folded columns={columns} item={item} context={context} /> : null}
                </TableCell>
              ))}
              <TableCell className={cn('align-top whitespace-nowrap max-sm:hidden', role && ROLES[role].className)}>
                {role ? ROLES[role].label : <span className="sr-only">Not cited</span>}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

/**
 * The columns a phone-width table leaves out, as small labelled lines under the main cell, so nothing
 * the wide table shows is lost. They are hidden from a wide table, which has the columns.
 */
function Folded({ columns, item, context }: { columns: Column[]; item: EvidenceItem; context: RenderContext }) {
  return (
    <>
      {columns
        .filter((column) => column.wide)
        .map((column) => {
          const value = column.render(item, context)
          if (value === NONE) return null
          return (
            <span key={column.head} className="block font-sans text-[13px] text-ink-muted sm:hidden">
              {column.head}: {value}
            </span>
          )
        })}
    </>
  )
}
