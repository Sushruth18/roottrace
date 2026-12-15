import { ExternalLinkIcon } from 'lucide-react'
import { toast } from 'sonner'

import { FieldLabel } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { useEvidence } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import type { CitationVerification } from '@/types/api'

// The drawer is a panel: critical text fails AA on it, so colour goes on the outline only.
const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy text-foreground',
  contradicted: 'border-critical text-foreground',
  unverified: 'border-dashed border-ink-muted text-foreground',
  hallucinated: 'border-critical text-foreground',
}

const VERIFICATION_LABELS: Record<CitationVerification, string> = {
  verified: 'Verified',
  contradicted: 'Contradicted',
  unverified: 'Unverified',
  hallucinated: 'Hallucinated',
}

function formatUtcTimestamp(iso: string | null): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

function renderSummaryValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  return JSON.stringify(value, null, 2)
}

interface EvidenceDrawerProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  investigationId: string
  evidenceId: string | null
  verification?: CitationVerification
}

export function EvidenceDrawer({
  open,
  onOpenChange,
  investigationId,
  evidenceId,
  verification,
}: EvidenceDrawerProps) {
  const { data: item, isLoading, isError, error } = useEvidence(
    investigationId,
    evidenceId ?? '',
  )

  const summaryEntries = item
    ? Object.entries(item.summary).filter(([key]) => key !== 'text')
    : []
  const displayVerification = verification ?? item?.verification ?? undefined

  const handleCopyQuery = async (query: string) => {
    try {
      await navigator.clipboard.writeText(query)
      toast.success('Query copied to clipboard')
    } catch {
      toast.error('The query was not copied')
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader className="gap-2 border-b p-6">
          <div className="flex flex-wrap items-center gap-2 pr-8">
            <SheetTitle className="font-mono text-lg text-foreground">
              {evidenceId ?? 'Evidence'}
            </SheetTitle>
            {displayVerification ? (
              <Badge variant="outline" className={VERIFICATION_STYLES[displayVerification]}>
                {VERIFICATION_LABELS[displayVerification]}
              </Badge>
            ) : null}
          </div>
          <SheetDescription>
            {item ? (
              <>
                {humanize(item.type)} on{' '}
                <span translate="no">{item.service ?? 'no service'}</span>, from investigation{' '}
                {investigationId || 'unknown'}
              </>
            ) : (
              `From investigation ${investigationId || 'unknown'}`
            )}
          </SheetDescription>
        </SheetHeader>

        <div className="flex flex-col gap-6 px-6 pb-6">
          {isLoading ? (
            <div className="flex flex-col gap-4">
              <p className="text-sm text-muted-foreground">Loading evidence…</p>
              <Skeleton className="h-6 w-3/4" />
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-32 w-full" />
            </div>
          ) : isError ? (
            <p role="alert" className="border-l-2 border-critical pl-4 text-sm text-foreground">
              {error instanceof Error ? error.message : 'This evidence item could not be loaded.'}
            </p>
          ) : !item ? (
            <p className="text-sm text-muted-foreground">Select a citation to inspect evidence.</p>
          ) : (
            <>
              <div className="flex flex-col gap-1">
                <FieldLabel>Summary</FieldLabel>
                <p className="text-base leading-relaxed text-foreground">
                  {item.summary.text ?? '—'}
                </p>
              </div>

              <dl className="grid grid-cols-2 gap-4 text-sm">
                <div className="flex flex-col gap-1">
                  <dt className="text-xs text-muted-foreground">Start</dt>
                  <dd className="text-foreground">{formatUtcTimestamp(item.ts_start)}</dd>
                </div>
                <div className="flex flex-col gap-1">
                  <dt className="text-xs text-muted-foreground">End</dt>
                  <dd className="text-foreground">{formatUtcTimestamp(item.ts_end)}</dd>
                </div>
              </dl>

              {summaryEntries.length > 0 ? (
                <div className="flex flex-col gap-2">
                  <FieldLabel>Raw details</FieldLabel>
                  <div className="flex flex-col divide-y border-y">
                    {summaryEntries.map(([key, value]) => {
                      const formatted = renderSummaryValue(value)
                      const isMultiline = formatted.includes('\n')
                      return (
                        <div key={key} className="flex flex-col gap-1 py-2">
                          <span className="text-xs text-muted-foreground">{humanize(key)}</span>
                          {isMultiline ? (
                            <pre className="overflow-x-auto rounded-control bg-diff-bg p-2 font-mono text-xs text-foreground">
                              {formatted}
                            </pre>
                          ) : (
                            <span className="font-mono text-xs break-all text-foreground">
                              {formatted}
                            </span>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              ) : null}

                            <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <FieldLabel>Query</FieldLabel>
                  {item.query ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      onClick={() => handleCopyQuery(item.query)}
                    >
                      Copy query
                    </Button>
                  ) : null}
                </div>
                {item.query ? (
                  <pre className="overflow-x-auto rounded-control border border-line bg-diff-bg p-4 font-mono text-xs text-foreground">
                    {item.query}
                  </pre>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No query was recorded for this evidence item.
                  </p>
                )}
              </div>

              {item.source_url ? (
                <div>
                  <Button variant="outline" size="sm" asChild>
                    <a href={item.source_url} target="_blank" rel="noopener noreferrer">
                      Open in source
                      <ExternalLinkIcon className="size-3" aria-label="opens in a new tab" />
                    </a>
                  </Button>
                </div>
              ) : null}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
