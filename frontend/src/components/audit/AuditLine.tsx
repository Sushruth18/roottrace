import { useId, useState, type ReactNode } from 'react'
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'
import { Link } from 'react-router'

import { AuditMark } from '@/components/audit/AuditMark'
import { Button } from '@/components/ui/button'
import {
  actorName,
  auditEntryLink,
  auditPayload,
  auditTitle,
  isConfigMapEntry,
  groupByIstDay,
  lineState,
  type ChainState,
  type LineState,
} from '@/lib/auditView'
import { formatIstTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { AuditActor, AuditLogEntry } from '@/types/api'

const LEGEND: readonly AuditActor[] = ['system', 'gemini', 'user', 'executor']
const LINK = 'font-bold text-link underline-offset-4 hover:underline'

/** The entries on one thick line, by their day in India, in the order given (newest first). */
export function AuditLine({ entries, chain, actions }: { entries: AuditLogEntry[]; chain: ChainState; actions?: ReactNode }) {
  const id = useId()
  return groupByIstDay(entries).map(({ day, entries: ofDay }, i) => {
    const headingId = `${id}-${ofDay[0].id}`
    return (
      <div key={ofDay[0].id}>
        <div
          data-line={segment(lineState(chain, ofDay[0].id))}
          className="audit-day flex flex-wrap items-center justify-between gap-x-8 gap-y-3.5"
        >
          <h2 id={headingId} className="type-street-heading">
            {day}
            {i === 0 ? ', newest first' : ''}
          </h2>
          {i === 0 ? (
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
              <Legend />
              {actions}
            </div>
          ) : null}
        </div>
        <ol aria-labelledby={headingId}>
          {ofDay.map((entry) => (
            <AuditItem key={entry.id} entry={entry} line={lineState(chain, entry.id)} />
          ))}
        </ol>
      </div>
    )
  })
}

/** One entry by itself, opened. */
export function AuditSingle({ entry, chain }: { entry: AuditLogEntry; chain: ChainState }) {
  return (
    <ol>
      <AuditItem entry={entry} line={lineState(chain, entry.id)} defaultExpanded />
    </ol>
  )
}

/** Above the broken entry nothing was checked. */
const segment = (line: LineState) => (line === 'checked' ? 'checked' : 'unchecked')

function Legend() {
  return (
    <ul aria-label="Marks" className="flex flex-wrap items-center gap-x-5 gap-y-2 text-base font-semibold">
      {LEGEND.map((actor) => (
        <li key={actor} className="inline-flex items-center gap-2 whitespace-nowrap">
          <AuditMark actor={actor} />
          {actorName(actor)}
        </li>
      ))}
    </ul>
  )
}

function AuditItem({ entry, line, defaultExpanded = false }: { entry: AuditLogEntry; line: LineState; defaultExpanded?: boolean }) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const detailsId = useId()
  const link = auditEntryLink(entry)
  const title = auditTitle(entry)
  return (
    <li className="border-b border-rule">
      <div data-line={line} className="audit-row">
        {line === 'broken' ? (
          <svg data-crack="" aria-hidden="true" viewBox="0 0 46 100" preserveAspectRatio="none" className="audit-crack">
            <path d="M20 0L24 13L5 31L20 46L6 63L25 81L20 100H26L38 80L20 62L40 47L19 32L38 14L26 0Z" />
          </svg>
        ) : null}
        <AuditMark actor={entry.actor} />
        <time dateTime={entry.at} className="text-base tabular-nums">
          {formatIstTime(entry.at)}
        </time>
        <div className="audit-event min-w-0 wrap-anywhere">
          {title ? <p className="text-[20px] leading-tight font-bold">{title}</p> : null}
          <p translate="no" className={cn('font-mono text-[14px]', !title && 'text-base font-bold')}>
            {entry.event}
          </p>
          {line === 'broken' ? <p className="mt-1 text-base font-bold text-critical-text">The line breaks here.</p> : null}
        </div>
        <p className="audit-who text-base">{actorName(entry.actor)}</p>
        <div className="audit-what min-w-0">
          <p className="text-base">{entry.entity}</p>
          <p translate="no" className="font-mono text-[14px] break-all">
            {entry.entity === 'incident' && link ? (
              <Link to={link.to} className={LINK}>
                {entry.entity_id}
              </Link>
            ) : (
              entry.entity_id
            )}
          </p>
        </div>
        <Button
          type="button"
          variant="band"
          size="icon-street"
          className="audit-open"
          aria-expanded={expanded}
          aria-controls={detailsId}
          aria-label={`Details for entry ${entry.id}`}
          onClick={() => setExpanded((open) => !open)}
        >
          {expanded ? <ChevronDownIcon aria-hidden="true" /> : <ChevronRightIcon aria-hidden="true" />}
        </Button>
      </div>
      {expanded ? (
        // Below the broken entry are the older ones, and those passed.
        <div id={detailsId} data-line={line === 'broken' ? 'checked' : line} className="audit-details">
          <div role="group" aria-label={`Details of entry ${entry.id}`} className="flex min-w-0 flex-col gap-4">
            <dl className="grid min-w-0 gap-x-6 gap-y-2 text-[15px] min-[600px]:grid-cols-[max-content_minmax(0,1fr)]">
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
                  <Link to={link.to} className={LINK}>
                    {link.label}
                  </Link>
                </Detail>
              ) : null}
            </dl>
            <p className="text-[14px] text-ink-muted">
              {isConfigMapEntry(entry) ? 'Selected action fields and stored hashes, in UTC.' : 'Payload and hashes as stored, in UTC.'}
            </p>
            <pre
              aria-label={`Payload of entry ${entry.id}`}
              tabIndex={0}
              className="max-h-96 overflow-auto overscroll-contain rounded-control bg-diff-bg p-4 font-mono text-[13px] leading-relaxed whitespace-pre-wrap break-all text-ink"
            >
              {JSON.stringify(auditPayload(entry), null, 2)}
            </pre>
          </div>
        </div>
      ) : null}
    </li>
  )
}

function Detail({ label, children, mono }: { label: string; children: ReactNode; mono?: boolean }) {
  return (
    <>
      <dt className="font-bold">{label}</dt>
      <dd className={cn('min-w-0 break-all', mono && 'font-mono text-[14px]')} translate="no">
        {children}
      </dd>
    </>
  )
}
