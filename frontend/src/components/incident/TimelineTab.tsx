import { MechanismText } from '@/components/incident/CitationChip'
import { Section, StateNote } from '@/components/layout/Section'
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
}

/** An alert says its severity. Colour only marks a fault; the words carry the same meaning. */
function labelOf(entry: TimelineEntry): string {
  if (entry.kind === 'alert') return `${capitalize(entry.tone === 'critical' ? 'critical' : entry.tone === 'warning' ? 'warning' : 'info')} alert`
  return KIND_LABELS[entry.kind]
}

const TONE_TEXT = { critical: 'text-critical-text', warning: 'text-warning-text' } as const
const TONE_DOT = { critical: 'bg-critical', warning: 'bg-warning' } as const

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
    body = <StateNote>Loading timeline…</StateNote>
  } else if (entries.length === 0) {
    body =
      all.length > 0 && selectedService ? (
        <div className="flex flex-col items-start gap-2">
          <StateNote className="pb-0">
            No events involve <span translate="no">{selectedService}</span>.
          </StateNote>
          <Button type="button" variant="outline" size="sm" onClick={onClearService}>
            Show all services
          </Button>
        </div>
      ) : failed.length > 0 ? null : (
        <StateNote>No events have been recorded for this incident yet.</StateNote>
      )
  } else {
    body = (
      <ol className="flex flex-col">
        {withGaps(entries).map((row, index) => {
          if (row.type === 'day') {
            return (
              <li key={`day-${row.date}`} className={cn('pb-1 text-[13px] font-bold text-ink-muted', index > 0 && 'pt-3')}>
                {row.date}
              </li>
            )
          }
          if (row.type === 'gap') {
            return (
              <li key={`gap-${index}`} className="grid grid-cols-[4.75rem_minmax(0,1fr)] gap-x-3">
                <span aria-hidden />
                <span className="border-l border-line py-1.5 pl-4 text-[13px] text-ink-muted italic">{row.label}</span>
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
    <Section
      title="Timeline"
      description={loading.length === 0 && entries.length > 0 ? 'Times are IST. Each line says what was known at that moment.' : undefined}
    >
      {loading.length === 0 && failed.length > 0 ? (
        <div className="flex flex-col items-start gap-2">
          {failed.map((source) => (
            <StateNote key={source.name} tone="critical" className="pb-0">
              The {source.name} could not be loaded, so this timeline is incomplete
              {source.error instanceof Error ? `: ${source.error.message}` : '.'}
            </StateNote>
          ))}
          <Button type="button" variant="outline" size="sm" onClick={() => failed.forEach((s) => void s.refetch())}>
            Try again
          </Button>
        </div>
      ) : null}
      {body}
    </Section>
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
    <li className="grid grid-cols-[4.75rem_minmax(0,1fr)] gap-x-3">
      <time dateTime={entry.at} className="pt-0.5 text-[13px] text-ink-muted tabular-nums">
        {formatIstClock(entry.at)}
      </time>
      <div className="relative flex min-w-0 flex-col gap-0.5 border-l border-line pb-3 pl-4">
        <span
          aria-hidden
          className={cn(
            'absolute top-2 -left-[4.5px] size-2 rounded-full',
            entry.tone ? TONE_DOT[entry.tone] : 'bg-line-strong',
          )}
        />
        <p className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          {/* The label names the kind. A headline that already starts with it ("Investigation started") needs none. */}
          {entry.headline.startsWith(labelOf(entry)) ? null : (
            <span className={cn('text-[13px] font-bold', entry.tone ? TONE_TEXT[entry.tone] : 'text-ink-muted')}>
              {labelOf(entry)}{' '}
            </span>
          )}
          {text(entry.headline, cn('font-bold', entry.headline.startsWith(labelOf(entry)) && entry.tone && TONE_TEXT[entry.tone]))}
        </p>
        {entry.details?.map((detail, i) => (
          <p key={i} className="max-w-prose">
            {text(detail, 'text-ink-muted')}
          </p>
        ))}
        {entry.writtenBy ? <p className="text-[13px] text-ink-muted">Written by {entry.writtenBy}</p> : null}
      </div>
    </li>
  )
}
