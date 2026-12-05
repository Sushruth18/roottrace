import { CopyIcon, ExternalLinkIcon } from 'lucide-react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Separator } from '@/components/ui/separator'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { useEvidence } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type { CitationVerification } from '@/types/api'

const VERIFICATION_STYLES: Record<CitationVerification, string> = {
  verified: 'border-healthy/50 bg-healthy/10 text-healthy',
  contradicted: 'border-critical/50 bg-critical/10 text-critical',
  unverified: 'border-border bg-muted text-muted-foreground',
  hallucinated: 'border-critical/50 bg-critical/10 text-critical',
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
      toast.error('Failed to copy query')
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader className="gap-2 border-b pb-4">
          <div className="flex flex-wrap items-center gap-2 pr-8">
            <SheetTitle className="font-mono text-base text-primary">
              {evidenceId ?? 'Evidence'}
            </SheetTitle>
            {item ? (
              <>
                <Badge variant="outline" className="font-mono text-xs text-foreground">
                  {item.type}
                </Badge>
                <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
                  {item.service ?? '—'}
                </Badge>
              </>
            ) : null}
            {displayVerification ? (
              <Badge
                variant="outline"
                className={cn('capitalize', VERIFICATION_STYLES[displayVerification])}
              >
                {displayVerification}
              </Badge>
            ) : null}
          </div>
          <SheetDescription className="font-mono text-xs">
            investigation: {investigationId || '—'}
          </SheetDescription>
        </SheetHeader>

        <div className="flex flex-col gap-6 p-4">
          {isLoading ? (
            <div className="flex flex-col gap-4">
              <Skeleton className="h-6 w-3/4" />
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-32 w-full" />
            </div>
          ) : isError ? (
            <div className="rounded-lg border border-critical/40 bg-critical/5 p-4 text-sm text-critical">
              {error instanceof Error ? error.message : 'Failed to load evidence item.'}
            </div>
          ) : !item ? (
            <p className="text-sm text-muted-foreground">Select a citation to inspect evidence.</p>
          ) : (
            <>
              <div className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground">Summary</p>
                <p className="text-sm leading-relaxed text-foreground">
                  {item.summary.text ?? '—'}
                </p>
              </div>

              <div className="grid grid-cols-2 gap-4 rounded-lg border bg-background p-4 text-xs">
                <div className="space-y-2">
                  <p className="text-muted-foreground">Start</p>
                  <p className="font-mono text-foreground">{formatUtcTimestamp(item.ts_start)}</p>
                </div>
                <div className="space-y-2">
                  <p className="text-muted-foreground">End</p>
                  <p className="font-mono text-foreground">{formatUtcTimestamp(item.ts_end)}</p>
                </div>
              </div>

              {summaryEntries.length > 0 ? (
                <div className="space-y-2">
                  <p className="text-xs font-medium text-muted-foreground">Details</p>
                  <div className="flex flex-col gap-2 rounded-lg border bg-background p-4">
                    {summaryEntries.map(([key, value]) => {
                      const formatted = renderSummaryValue(value)
                      const isMultiline = formatted.includes('\n')
                      return (
                        <div key={key} className="flex flex-col gap-2 border-b pb-2 last:border-b-0 last:pb-0">
                          <span className="font-mono text-xs text-muted-foreground">{key}</span>
                          {isMultiline ? (
                            <pre className="overflow-x-auto rounded bg-surface p-2 font-mono text-xs text-foreground">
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

              <Separator />

              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-medium text-muted-foreground">Query</p>
                  {item.query ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      onClick={() => handleCopyQuery(item.query)}
                    >
                      <CopyIcon className="size-3" />
                      Copy
                    </Button>
                  ) : null}
                </div>
                <pre className="overflow-x-auto rounded-lg border bg-background p-4 font-mono text-xs text-foreground">
                  {item.query || 'No query recorded for this evidence item.'}
                </pre>
              </div>

              {item.source_url ? (
                <div>
                  <Button variant="outline" size="sm" asChild>
                    <a href={item.source_url} target="_blank" rel="noopener noreferrer">
                      Open in source
                      <ExternalLinkIcon className="size-3" />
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
