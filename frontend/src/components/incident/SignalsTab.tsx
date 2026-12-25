import { useContext, useId, useRef, type ReactNode, type Ref } from 'react'
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'

import { SignalTable } from '@/components/incident/SignalTable'
import { RefreshFailed, RetryButton, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { parseLogCap, type LogCap } from '@/lib/logCap'
import { OpenEvidenceContext, type SelectEvidence } from '@/lib/openEvidence'
import { hasFilters, SIGNAL_GROUPS, type SignalGroup } from '@/lib/signals'
import type { SignalsView } from '@/lib/useSignalsView'
import { cn } from '@/lib/utils'
import type { EvidenceItem, EvidenceType, Service } from '@/types/api'
import { SERVICES } from '@/types/domain'

/** What the list query reports. Kept to what this tab reads, so a test can hand it over directly. */
export interface SignalsQuery {
  items: readonly EvidenceItem[] | undefined
  isLoading: boolean
  isError: boolean
  error: unknown
  refetch: () => unknown
}

interface SignalsTabProps {
  /** Empty before the incident has an investigation. */
  investigationId: string
  query: SignalsQuery
  /** False until the rank 1 hypothesis is known: "Cited only" cannot answer before then. */
  citationsKnown: boolean
  view: SignalsView
  /** The service picked on the map: the select shows it and cannot change it. */
  mapService: Service | null
  onSelectEvidence: SelectEvidence
  /** The investigation's data gaps. One of them can say that error log lines were capped. */
  dataGaps?: readonly string[]
}

/** The filters stand with the street's buttons. */
const FILTER = 'rounded-chip border-2 border-current bg-transparent text-base data-[size=default]:h-11.5'

/** The tab's title and what it lists, with the filters on its right. */
function Header({
  description,
  headingRef,
  children,
}: {
  description?: string
  headingRef?: Ref<HTMLSpanElement>
  children?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5">
      <div>
        {/* Focus lands here when the drawer's opener has left the page. */}
        <h2 className="type-street-heading">
          <span ref={headingRef} data-evidence-heading>
            Signals
          </span>
        </h2>
        {/* Always there, so what a filter leaves is announced. */}
        <div role="status">{description ? <p className="pt-2.5 text-[17px]">{description}</p> : null}</div>
      </div>
      {children}
    </div>
  )
}

export function SignalsTab({
  investigationId,
  query,
  citationsKnown,
  view,
  mapService,
  onSelectEvidence,
  dataGaps,
}: SignalsTabProps) {
  const openId = useContext(OpenEvidenceContext)
  const headingRef = useRef<HTMLSpanElement>(null)
  const logCap = parseLogCap(dataGaps)
  const { filters, urlFilters, groups, open, roles } = view
  const filtered = hasFilters(filters)
  const items = query.items

  if (!investigationId) {
    return <Header description="Run an investigation to collect telemetry signals for this incident." />
  }

  // A refresh that failed after the list loaded keeps the list; only a first load that failed has nothing.
  const failed = query.isError && !items
  const waiting = query.isLoading || (filters.citedOnly && !citationsKnown && !failed)
  const shown = groups.reduce((n, g) => n + g.items.length, 0)

  let body
  if (waiting) {
    body = <StateNote className="py-0 text-[18px]">Loading signals…</StateNote>
  } else if (failed) {
    body = (
      <div className="flex flex-col items-start gap-4">
        <StateNote tone="critical" className="py-0 text-[18px]">
          {query.error instanceof Error ? query.error.message : 'Signals could not be loaded.'}
        </StateNote>
        <RetryButton onRetry={() => void query.refetch()} />
      </div>
    )
  } else if (!items || items.length === 0) {
    body = <StateNote className="py-0 text-[18px]">This investigation collected no signals.</StateNote>
  } else if (groups.length === 0) {
    body = (
      <div className="flex flex-col items-start gap-4">
        <StateNote className="py-0 text-[18px]">No signals match these filters.</StateNote>
        {mapService ? null : (
          <Button
            type="button"
            variant="line"
            size="street"
            onClick={() => {
              view.setFilters({ type: null, service: null, citedOnly: false })
              // This button goes with the filters.
              if (headingRef.current) {
                focusableUntilBlur(headingRef.current)
                headingRef.current.focus()
              }
            }}
          >
            Clear filters
          </Button>
        )}
      </div>
    )
  } else {
    body = (
      <div className="flex flex-col gap-12">
        {groups.map((group) => (
          <GroupSection
            key={group.type}
            group={group}
            isOpen={open.has(group.type)}
            onToggle={() => view.toggleGroup(group.type)}
            roles={roles}
            openId={openId}
            onSelectEvidence={onSelectEvidence}
            logCap={logCap}
          />
        ))}
      </div>
    )
  }

  return (
    <section className="flex flex-col gap-8">
      <Header
        headingRef={headingRef}
        description={
        items && items.length > 0 && !waiting && !failed
          ? filtered
            ? `${shown} of ${items.length} signals match. Times are IST.`
            : `${items.length} signals. Times are IST.`
          : undefined
      }
      >
        <div className="flex flex-wrap items-center gap-2.5">
          <Select
            value={filters.type ?? 'all'}
            onValueChange={(value) =>
              view.setFilters({ type: value === 'all' ? null : (value as EvidenceType) })
            }
          >
            <SelectTrigger aria-label="Filter signals by type" className={cn(FILTER, 'w-48')}>
              <SelectValue placeholder="All types" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All types</SelectItem>
              {SIGNAL_GROUPS.map(({ type, label }) => (
                <SelectItem key={type} value={type}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select
            value={mapService ?? urlFilters.service ?? 'all'}
            disabled={mapService !== null}
            onValueChange={(value) =>
              view.setFilters({ service: value === 'all' ? null : (value as Service) })
            }
          >
            <SelectTrigger aria-label="Filter signals by service" className={cn(FILTER, 'w-40')}>
              <SelectValue placeholder="All services" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All services</SelectItem>
              {SERVICES.map((svc) => (
                <SelectItem key={svc} value={svc} translate="no">
                  {svc}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Button
            type="button"
            variant={filters.citedOnly ? 'solid' : 'line'}
            size="street"
            aria-pressed={filters.citedOnly}
            onClick={() => view.setFilters({ citedOnly: !filters.citedOnly })}
          >
            Cited only
          </Button>
        </div>
      </Header>
      {query.isError && items ? (
        <RefreshFailed what="signals" error={query.error} onRetry={() => void query.refetch()} />
      ) : null}
      {body}
    </section>
  )
}

interface GroupSectionProps {
  group: SignalGroup
  isOpen: boolean
  onToggle: () => void
  roles: SignalsView['roles']
  openId: string | null
  onSelectEvidence: SelectEvidence
  logCap: LogCap | null
}

function GroupSection({ group, isOpen, onToggle, roles, openId, onSelectEvidence, logCap }: GroupSectionProps) {
  const tableId = useId()
  const headingId = useId()
  const count = group.items.length === group.total ? `${group.total}` : `${group.items.length} of ${group.total}`
  const Chevron = isOpen ? ChevronDownIcon : ChevronRightIcon

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h3 id={headingId} className="type-street-part">
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={tableId}
          onClick={onToggle}
          className="-ml-1.5 inline-flex min-h-11 items-center gap-2 rounded-chip pr-3 pl-1.5 text-left hover:bg-current/10"
        >
          <Chevron className="size-6 shrink-0" strokeWidth={2.5} aria-hidden />
          {group.label}{' '}
          <span className="font-bold whitespace-nowrap text-ink-muted">{isOpen ? count : `${group.items.length} hidden`}</span>
        </button>
      </h3>
      {isOpen ? (
        <SignalTable id={tableId} group={group} roles={roles} openId={openId} onSelectEvidence={onSelectEvidence} logCap={logCap} />
      ) : (
        // aria-controls needs its target to exist; the table itself is not rendered while closed.
        <div id={tableId} hidden />
      )}
    </section>
  )
}
