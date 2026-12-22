import { useEffect, useRef } from 'react'
import { RefreshCwIcon, XIcon } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'

import { AuditFilters } from '@/components/audit/AuditFilters'
import { AuditTable } from '@/components/audit/AuditTable'
import { ChainBanner } from '@/components/audit/ChainBanner'
import { PageHeader } from '@/components/layout/PageHeader'
import { Section, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import {
  auditFieldErrors,
  clearAuditFilters,
  hasAuditFilters,
  readAuditFilters,
  readEntryParam,
  setAuditParam,
  uniqueNewestFirst,
  withEntryParam,
  type AuditFilterKey,
} from '@/lib/auditView'
import { useAuditEntry, useAuditList } from '@/lib/queries'

export function AuditPage() {
  const [params, setParams] = useSearchParams()
  const filters = readAuditFilters(params)
  const entryId = readEntryParam(params)
  const filtered = hasAuditFilters(filters)

  const list = useAuditList(filters)
  const entries = uniqueNewestFirst(list.data?.pages.flat() ?? [])
  // An error with pages in hand means an older page failed: the entries stay, the footer says so.
  const listFailed = list.isError && !list.data
  const fieldErrors = listFailed ? auditFieldErrors(list.error) : null

  const queryClient = useQueryClient()
  const refresh = () => void queryClient.resetQueries({ queryKey: ['auditLog', 'list'] })

  // Filters are the only thing the list follows; the chain banner does not see them.
  const changeFilter = (key: AuditFilterKey, value: string) => {
    const isText = key !== 'actor'
    setParams((prev) => setAuditParam(prev, key, value), { replace: isText })
  }

  return (
    <>
      <PageHeader title="Audit" subtitle="Every review, approval and action, with who and when." />

      <ChainBanner />

      {entryId !== null ? (
        <PinnedEntry
          key={entryId}
          id={entryId}
          onClose={() => setParams((prev) => withEntryParam(prev, null), { replace: true })}
        />
      ) : null}

      <AuditFilters
        filters={filters}
        errors={fieldErrors}
        onChange={changeFilter}
        onClear={() => setParams((prev) => clearAuditFilters(prev))}
      />

      <Section
        title="Entries"
        description="Newest first."
        actions={
          <Button type="button" variant="outline" onClick={refresh} disabled={list.isPending}>
            <RefreshCwIcon aria-hidden="true" />
            Refresh
          </Button>
        }
      >
        {list.isPending ? (
          <div className="flex flex-col gap-3">
            <p role="status" className="text-sm text-muted-foreground">
              Loading audit entries…
            </p>
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : listFailed ? (
          fieldErrors ? (
            <StateNote tone="critical">
              {fieldErrors.page
                ? `These filters can't be applied: ${fieldErrors.page}`
                : "These filters can't be applied. Fix the field marked above."}
            </StateNote>
          ) : (
            <div className="flex flex-wrap items-center gap-4">
              <StateNote tone="critical" className="py-0">
                Couldn't load the audit log. {list.error instanceof Error ? list.error.message : ''}
              </StateNote>
              <Button type="button" variant="outline" onClick={() => void list.refetch()}>
                Try again
              </Button>
            </div>
          )
        ) : entries.length === 0 ? (
          <StateNote>{filtered ? 'No entries match these filters.' : 'The audit log is empty.'}</StateNote>
        ) : (
          <>
            <AuditTable entries={entries} />
            <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
              <p className="text-sm text-muted-foreground">
                {entries.length} {entries.length === 1 ? 'entry' : 'entries'} loaded
              </p>
              {list.isFetchNextPageError ? (
                <div className="flex flex-wrap items-center gap-4">
                  <StateNote tone="critical" className="py-0">
                    Couldn't load older entries.
                  </StateNote>
                  <Button type="button" variant="outline" onClick={() => void list.fetchNextPage()}>
                    Try again
                  </Button>
                </div>
              ) : list.hasNextPage ? (
                <Button
                  type="button"
                  variant="outline"
                  disabled={list.isFetchingNextPage}
                  onClick={() => void list.fetchNextPage()}
                >
                  {list.isFetchingNextPage ? 'Loading older entries…' : 'Load older entries'}
                </Button>
              ) : (
                <p className="text-sm text-muted-foreground">No older entries.</p>
              )}
            </div>
          </>
        )}
      </Section>
    </>
  )
}

/** One entry by id (the broken one, from the banner), opened above the filtered list, whatever the filters. */
function PinnedEntry({ id, onClose }: { id: number; onClose: () => void }) {
  const entry = useAuditEntry(id)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])

  return (
    <section aria-labelledby="audit-pinned-heading" className="mb-8 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2 id="audit-pinned-heading" ref={heading} tabIndex={-1} className="text-base font-bold text-foreground outline-offset-4">
          Entry {id}
        </h2>
        <Button type="button" variant="ghost" onClick={onClose}>
          <XIcon aria-hidden="true" />
          Close entry
        </Button>
      </div>
      {entry.isPending ? (
        <StateNote>Loading entry {id}…</StateNote>
      ) : entry.isError ? (
        <StateNote tone="critical">Couldn't load entry {id}.</StateNote>
      ) : entry.data === null ? (
        <StateNote>Entry {id} is not in the log.</StateNote>
      ) : (
        <AuditTable entries={[entry.data]} expandAll />
      )}
    </section>
  )
}
