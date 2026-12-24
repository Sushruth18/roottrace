import { useState } from 'react'
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'
import { Link } from 'react-router'

import { ScrollBox } from '@/components/layout/ScrollBox'
import { Button } from '@/components/ui/button'
import { auditEntryLink } from '@/lib/auditView'

import { formatIstDateTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { AuditLogEntry } from '@/types/api'

// Wide screens: one line per entry. Under md each entry becomes a small stack, so nothing needs a sideways
// scroll at phone width. The table roles are set by hand because display: grid drops the native ones.
const CELL = 'px-2 py-2 align-top max-md:p-0'

function Detail({ label, children, mono }: { label: string; children: React.ReactNode; mono?: boolean }) {
  return (
    <>
      <dt className="text-[13px] font-bold text-muted-foreground">{label}</dt>
      <dd className={cn('min-w-0 break-all text-[13px] text-foreground', mono && 'font-mono')} translate="no">
        {children}
      </dd>
    </>
  )
}

function AuditRow({ entry, defaultExpanded }: { entry: AuditLogEntry; defaultExpanded: boolean }) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const detailsId = `audit-entry-${entry.id}`
  const link = auditEntryLink(entry)

  return (
    <>
      <tr
        role="row"
        className="border-b hover:bg-tile-2 has-aria-expanded:bg-tile-2 max-md:grid max-md:grid-cols-[auto_minmax(0,1fr)_auto] max-md:items-center max-md:gap-x-2 max-md:gap-y-1 max-md:px-2 max-md:py-2"
      >
        <td role="cell" className={cn(CELL, 'w-10 max-md:row-span-1')}>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-expanded={expanded}
            aria-controls={detailsId}
            aria-label={`Details for entry ${entry.id}`}
            onClick={() => setExpanded((open) => !open)}
          >
            {expanded ? <ChevronDownIcon aria-hidden="true" /> : <ChevronRightIcon aria-hidden="true" />}
          </Button>
        </td>
        <td role="cell" className={cn(CELL, 'whitespace-nowrap text-muted-foreground')}>
          <time dateTime={entry.at}>{formatIstDateTime(entry.at)}</time>
        </td>
        <td role="cell" className={cn(CELL, 'text-foreground max-md:text-right')}>
          {entry.actor}
        </td>
        <td role="cell" className={cn(CELL, 'break-words text-foreground max-md:col-start-2 max-md:col-end-4 max-md:font-bold')}>
          {entry.event}
        </td>
        <td
          role="cell"
          data-label="Entity"
          className={cn(
            CELL,
            'text-foreground max-md:col-start-2 max-md:col-end-4 max-md:text-muted-foreground max-md:before:content-[attr(data-label)_":_"]',
          )}
        >
          {entry.entity}
        </td>
        <td
          role="cell"
          data-label="Entity ID"
          className={cn(
            CELL,
            'font-mono text-[13px] md:max-w-[22ch] md:truncate max-md:col-start-2 max-md:col-end-4 max-md:break-all max-md:text-muted-foreground max-md:before:font-sans max-md:before:content-[attr(data-label)_":_"]',
          )}
          translate="no"
          title={entry.entity_id}
        >
          {entry.entity === 'incident' && link ? (
            <Link to={link.to} className="text-primary underline-offset-4 hover:underline">
              {entry.entity_id}
            </Link>
          ) : (
            entry.entity_id
          )}
        </td>
      </tr>
      {expanded ? (
        <tr role="row" id={detailsId} className="border-b bg-tile-2 max-md:block">
          <td role="cell" colSpan={6} className="px-2 pb-4 max-md:block md:pl-12">
            <div role="group" aria-label={`Details of entry ${entry.id}`} className="flex min-w-0 flex-col gap-4 pt-2">
              <dl className="grid min-w-0 grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-2">
                <Detail label="Entry">{entry.id}</Detail>
                <Detail label="Entity ID" mono>
                  {entry.entity_id}
                </Detail>
                <Detail label="Hash" mono>
                  {entry.hash}
                </Detail>
                <Detail label="Previous hash" mono>
                  {entry.prev_hash ?? 'none'}
                </Detail>
                <Detail label="Actor user ID" mono>
                  {entry.actor_user_id ?? 'none'}
                </Detail>
                {link ? (
                  <Detail label="Opens">
                    <Link to={link.to} className="text-primary underline-offset-4 hover:underline">
                      {link.label}
                    </Link>
                  </Detail>
                ) : null}
              </dl>
              <p className="text-[13px] text-muted-foreground">Payload and hashes as stored, in UTC.</p>
              <pre
                aria-label={`Payload of entry ${entry.id}`}
                tabIndex={0}
                className="max-h-96 overflow-auto overscroll-contain rounded-control border border-line bg-diff-bg p-4 font-mono text-[13px] whitespace-pre-wrap break-all text-foreground"
              >
                {JSON.stringify(entry.payload, null, 2)}
              </pre>
            </div>
          </td>
        </tr>
      ) : null}
    </>
  )
}

/** The entries as a ruled table, in the order given. `expandAll` opens every row at first (a pinned entry). */
export function AuditTable({ entries, expandAll = false }: { entries: AuditLogEntry[]; expandAll?: boolean }) {
  return (
    <ScrollBox label="Audit log" className="border-y">
      <table role="table" className="w-full text-sm max-md:block">
        <thead role="rowgroup" className="max-md:sr-only">
          <tr role="row" className="border-b-[1.5px] border-line-strong">
            <th role="columnheader" scope="col" className="w-10 px-2 py-2">
              <span className="sr-only">Details</span>
            </th>
            {['Time (IST)', 'Actor', 'Event', 'Entity', 'Entity ID'].map((name) => (
              <th
                key={name}
                role="columnheader"
                scope="col"
                className="px-2 py-2 text-left text-[13px] font-bold whitespace-nowrap text-muted-foreground"
              >
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup" className="max-md:block [&>tr:last-child]:border-b-0">
          {entries.map((entry) => (
            <AuditRow key={entry.id} entry={entry} defaultExpanded={expandAll} />
          ))}
        </tbody>
      </table>
    </ScrollBox>
  )
}
