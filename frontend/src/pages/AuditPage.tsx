import { useEffect, useRef } from 'react'
import { RefreshCwIcon, XIcon } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'

import { AuditFilters } from '@/components/audit/AuditFilters'
import { AuditLine, AuditSingle } from '@/components/audit/AuditLine'
import { ChainBanner } from '@/components/audit/ChainBanner'
import { RetryButton, StateNote } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import {
  auditFieldErrors,
  chainState,
  clearAuditFilters,
  hasAuditFilters,
  readAuditFilters,
  readEntryParam,
  setAuditParam,
  uniqueNewestFirst,
  withEntryParam,
  type AuditFilterKey,
  type ChainState,
} from '@/lib/auditView'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { pageTitle } from '@/lib/pageTitle'
import { cn } from '@/lib/utils'
import { useAuditChain, useAuditEntry, useAuditList } from '@/lib/queries'

export function AuditPage() {
  const [params, setParams] = useSearchParams()
  const filters = readAuditFilters(params)
  const entryId = readEntryParam(params)
  const filtered = hasAuditFilters(filters)

  const heading = useRef<HTMLHeadingElement>(null)
  const check = useAuditChain()
  const chain = chainState(check)

  const list = useAuditList(filters)
  const entries = uniqueNewestFirst(list.data?.pages.flat() ?? [])
  // An error with pages in hand means an older page failed: the entries stay, the footer says so.
  const listFailed = list.isError && !list.data
  const fieldErrors = listFailed ? auditFieldErrors(list.error) : null

  const queryClient = useQueryClient()
  const refresh = () => void queryClient.resetQueries({ queryKey: ['auditLog', 'list'] })

  // Filters are the only thing the list follows; the check of the line does not see them.
  const changeFilter = (key: AuditFilterKey, value: string) => {
    const isText = key !== 'actor'
    // Drawn at once: React Router builds a change on the address as last drawn, so one made before then undoes this one.
    setParams((prev) => setAuditParam(prev, key, value), { replace: isText, flushSync: true })
  }

  const refreshButton = (
    <Button type="button" variant="line" size="street" onClick={refresh} disabled={list.isPending}>
      <RefreshCwIcon aria-hidden="true" />
      Refresh
    </Button>
  )

  const hasEntries = entries.length > 0 && !listFailed
  const none = list.isPending || listFailed ? null : filtered ? 'No entries match these filters.' : 'The audit log is empty.'

  return (
    <>
      <title>{pageTitle('Audit')}</title>
      <ChainBanner
        chain={chain}
        lastAt={Math.max(check.dataUpdatedAt, check.errorUpdatedAt)}
        onCheck={() => void check.refetch()}
        headingRef={heading}
      />

      {entryId !== null ? (
        <PinnedEntry
          key={entryId}
          id={entryId}
          chain={chain}
          onClose={() => {
            // The entry goes with its button: back to the heading above it.
            if (heading.current) {
              focusableUntilBlur(heading.current)
              heading.current.focus()
            }
            setParams((prev) => withEntryParam(prev, null), { replace: true })
          }}
        />
      ) : null}

      <Band as="section" tone="fog" aria-label="Filters">
        <StreetColumn className="pt-7 pb-8">
          <AuditFilters
            filters={filters}
            errors={fieldErrors}
            onChange={changeFilter}
            onClear={() => setParams((prev) => clearAuditFilters(prev), { flushSync: true })}
          />
        </StreetColumn>
      </Band>

      <Band as="section" tone="paper" aria-label="Entries" className="flex-1">
        <StreetColumn className="pb-16">
          {hasEntries ? (
            <AuditLine entries={entries} chain={chain} actions={refreshButton} />
          ) : (
            <div className="pt-11">
              <div className="mb-5.5 flex flex-wrap items-center justify-between gap-4">
                <h2 className="type-street-heading">Entries</h2>
                {refreshButton}
              </div>
              {list.isPending ? (
                <p role="status" className="text-[18px]">
                  Loading audit entries…
                </p>
              ) : listFailed ? (
                fieldErrors ? (
                  <StateNote tone="critical" className="py-0 text-[18px]">
                    {fieldErrors.page
                      ? `These filters can't be applied: ${fieldErrors.page}`
                      : "These filters can't be applied. Fix the field marked above."}
                  </StateNote>
                ) : (
                  <div className="flex flex-wrap items-center gap-4">
                    <StateNote tone="critical" className="py-0 text-[18px]">
                      Couldn't load the audit log. {list.error instanceof Error ? list.error.message : ''}
                    </StateNote>
                    <RetryButton onRetry={() => void list.refetch()} />
                  </div>
                )
              ) : null}
            </div>
          )}
          <div className={cn(hasEntries && 'flex flex-wrap items-center justify-between gap-x-6 gap-y-3 pt-6')}>
            {/* Always there, so what a filter leaves is announced. */}
            <p role="status" className={hasEntries ? 'text-base' : 'text-[18px]'}>
              {hasEntries ? `${entries.length} ${entries.length === 1 ? 'entry' : 'entries'} loaded` : none}
            </p>
            {!hasEntries ? null : list.isFetchNextPageError ? (
              <div className="flex flex-wrap items-center gap-4">
                <StateNote tone="critical" className="py-0 text-base">
                  Couldn't load older entries.
                </StateNote>
                <RetryButton onRetry={() => void list.fetchNextPage()} />
              </div>
            ) : list.hasNextPage ? (
              <Button
                type="button"
                variant="line"
                size="street"
                disabled={list.isFetchingNextPage}
                onClick={() => void list.fetchNextPage()}
              >
                {list.isFetchingNextPage ? 'Loading older entries…' : 'Load older entries'}
              </Button>
            ) : (
              <p className="text-base">No older entries.</p>
            )}
          </div>
        </StreetColumn>
      </Band>
    </>
  )
}

/** One entry by id (the broken one, from the banner), opened above the filtered list, whatever the filters. */
function PinnedEntry({ id, chain, onClose }: { id: number; chain: ChainState; onClose: () => void }) {
  const entry = useAuditEntry(id)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])

  return (
    <Band as="section" tone="paper" aria-labelledby="audit-pinned-heading">
      <StreetColumn className="flex flex-col gap-3 pt-8 pb-9">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2 id="audit-pinned-heading" ref={heading} tabIndex={-1} className="type-street-heading outline-offset-4">
          Entry {id}
        </h2>
        <Button type="button" variant="band" size="street" onClick={onClose}>
          <XIcon aria-hidden="true" />
          Close entry
        </Button>
      </div>
      {entry.isPending ? (
        <StateNote className="py-0 text-[18px]">Loading entry {id}…</StateNote>
      ) : entry.isError ? (
        <div className="flex flex-col items-start gap-4">
          <StateNote tone="critical" className="py-0 text-[18px]">Couldn't load entry {id}.</StateNote>
          <RetryButton onRetry={() => void entry.refetch()} />
        </div>
      ) : entry.data === null ? (
        <StateNote className="py-0 text-[18px]">Entry {id} is not in the log.</StateNote>
      ) : (
        <AuditSingle entry={entry.data} chain={chain} />
      )}
      </StreetColumn>
    </Band>
  )
}
