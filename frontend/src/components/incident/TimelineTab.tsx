import { MechanismText } from '@/components/incident/CitationChip'
import { TimelineMark } from '@/components/incident/TimelineMark'
import { StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import type { SelectEvidence } from '@/lib/openEvidence'
import { formatIstClock } from '@/lib/time'
import { buildTimeline, withGaps, type TimelineEntry } from '@/lib/timeline'
import { capitalize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { ActionRecord, Alert, EvidenceItem, Investigation, Service } from '@/types/api'

/** Where a part of the timeline comes from, and how loading it went. */
export interface TimelineSource {
  name: string
  isLoading: boolean
  isError: boolean
  error: unknown
  refetch: () => unknown
}

interface TimelineTabProps {
  alerts: Alert[]
  investigation: Investigation | null
  actions: ActionRecord[] | null | undefined
  evidence: readonly EvidenceItem[] | undefined
  /** The investigation and the actions, which load after the incident does. */
  sources: TimelineSource[]
  selectedService: Service | null
  onClearService: () => void
  onSelectEvidence: SelectEvidence
}

const KIND_LABELS: Record<TimelineEntry['kind'], string> = {
  alert: 'Alert',
  change: 'Change',
  investigation: 'Investigation',
  review: 'Review',
  action: 'Action',
  check: 'Check',
}

/** An alert says its severity. Colour only marks a fault; the words carry the same meaning. */
function labelOf(entry: TimelineEntry): string {
  if (entry.kind === 'alert') return `${capitalize(entry.tone === 'critical' ? 'critical' : entry.tone === 'warning' ? 'warning' : 'info')} alert`
  return KIND_LABELS[entry.kind]
}

const TONE_TEXT = { critical: 'text-critical-text', warning: 'text-warning-text' } as const
/** Time, mark, words. The line runs down the middle of the marks. */
const ROW = 'grid grid-cols-[4.5rem_36px_minmax(0,1fr)] gap-x-4 max-[701px]:grid-cols-[4rem_36px_minmax(0,1fr)] max-[701px]:gap-x-2.5'

export function TimelineTab({
  alerts,
  investigation,
  actions,
  evidence,
  sources,
  selectedService,
  onClearService,
  onSelectEvidence,
}: TimelineTabProps) {
  const loading = sources.filter((source) => source.isLoading)
  const failed = sources.filter((source) => source.isError)

  const all = buildTimeline({ alerts, investigation, actions, evidence })
  // An entry that names no service belongs to every view of the incident.
  const entries = selectedService ? all.filter((e) => !e.service || e.service === selectedService) : all
  const validIds = new Set<string>(evidence?.map((item) => item.id) ?? [])

  let body
  if (loading.length > 0) {
    body = <StateNote className="py-0 text-[18px]">Loading timeline…</StateNote>
  } else if (entries.length === 0) {
    body =
      all.length > 0 && selectedService ? (
        <div className="flex flex-col items-start gap-4">
          <StateNote className="py-0 text-[18px]">
            No events involve <span translate="no">{selectedService}</span>.
          </StateNote>
          <Button type="button" variant="line" size="street" onClick={onClearService}>
            Show all services
          </Button>
        </div>
      ) : failed.length > 0 ? null : (
        <StateNote className="py-0 text-[18px]">No events have been recorded for this incident yet.</StateNote>
      )
  } else {
    body = (
      <ol className="relative flex flex-col before:absolute before:inset-y-0 before:left-[calc(4.5rem+16px+15.5px)] before:w-1.25 before:bg-edge dark:before:bg-line-strong max-[701px]:before:left-[calc(4rem+10px+15.5px)]">
        {withGaps(entries).map((row, index) => {
          if (row.type === 'day') {
            return (
              <li key={`day-${row.date}`} className={cn(ROW, index > 0 && 'pt-4')}>
                <span className="type-street-part col-start-3 pb-5">{row.date}</span>
              </li>
            )
          }
          if (row.type === 'gap') {
            return (
              <li key={`gap-${index}`} className={ROW}>
                <span className="col-start-3 pb-7 text-base text-ink-muted italic">{row.label}</span>
              </li>
            )
          }
          return (
            <EntryRow
              key={row.entry.id}
              entry={row.entry}
              validIds={validIds}
              onSelectEvidence={onSelectEvidence}
            />
          )
        })}
      </ol>
    )
  }

  return (
    <section className="flex flex-col gap-8">
      <div className="flex flex-col gap-2.5">
        <h2 className="type-street-heading">Timeline</h2>
        {loading.length === 0 && entries.length > 0 ? (
          <p className="text-[17px]">Times are IST. Each line says what was known at that moment.</p>
        ) : null}
      </div>
      {loading.length === 0 && failed.length > 0 ? (
        <div className="flex flex-col items-start gap-4">
          {failed.map((source) => (
            <StateNote key={source.name} tone="critical" className="py-0 text-[18px]">
              The {source.name} could not be loaded, so this timeline is incomplete
              {source.error instanceof Error ? `: ${source.error.message}` : '.'}
            </StateNote>
          ))}
          <Button type="button" variant="line" size="street" onClick={() => failed.forEach((s) => void s.refetch())}>
            Try again
          </Button>
        </div>
      ) : null}
      {body}
    </section>
  )
}

function EntryRow({
  entry,
  validIds,
  onSelectEvidence,
}: {
  entry: TimelineEntry
  validIds: ReadonlySet<string>
  onSelectEvidence: SelectEvidence
}) {
  const text = (value: string, className?: string) => (
    <MechanismText
      as="span"
      reference
      keepUnknown
      text={value}
      validEvidenceIds={validIds}
      onSelectEvidence={onSelectEvidence}
      className={className}
    />
  )

  return (
    <li className={cn(ROW, 'pb-7')}>
      <time dateTime={entry.at} className="pt-1.25 text-[17px] leading-snug font-bold tabular-nums max-[701px]:text-[15px]">
        {formatIstClock(entry.at)}
      </time>
      <TimelineMark entry={entry} />
      <div className="flex min-w-0 flex-col gap-1 pt-1">
        <p className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
          {/* The label names the kind. A headline that already starts with it ("Investigation started") needs none. */}
          {entry.headline.startsWith(labelOf(entry)) ? null : (
            <span className={cn('text-base font-bold', entry.tone ? TONE_TEXT[entry.tone] : 'text-ink-muted')}>
              {labelOf(entry)}{' '}
            </span>
          )}
          {text(
            entry.headline,
            cn('text-[19px] leading-snug font-extrabold', entry.headline.startsWith(labelOf(entry)) && entry.tone && TONE_TEXT[entry.tone]),
          )}
        </p>
        {entry.details?.map((detail, i) => (
          <p key={i} className="max-w-prose text-[17px] leading-normal">
            {text(detail, 'text-[17px] leading-normal')}
          </p>
        ))}
        {entry.writtenBy ? <p className="text-[14px] text-ink-muted">Written by {entry.writtenBy}</p> : null}
      </div>
    </li>
  )
}
