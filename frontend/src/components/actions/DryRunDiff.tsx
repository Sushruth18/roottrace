import { CopyIcon } from 'lucide-react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'

interface DryRunDiffProps {
  diff: Record<string, unknown> | null
  actionHash: string | null
}

function truncateHash(hash: string): string {
  if (hash.length <= 24) return hash
  return `${hash.slice(0, 18)}…${hash.slice(-6)}`
}

export function DryRunDiff({ diff, actionHash }: DryRunDiffProps) {
  const handleCopyHash = async () => {
    if (!actionHash) return
    try {
      await navigator.clipboard.writeText(actionHash)
      toast.success('Action hash copied')
    } catch {
      toast.error('Failed to copy action hash')
    }
  }

  const changes = Array.isArray(diff?.changes) ? (diff.changes as unknown[]) : null
  const remainingEntries = diff
    ? Object.entries(diff).filter(([key]) => key !== 'changes')
    : []

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="space-y-2">
            <CardTitle className="text-sm font-medium">Dry run diff</CardTitle>
            <CardDescription>
              Server-side Kubernetes dry-run preview bound to the approval token hash.
            </CardDescription>
          </div>

          {actionHash ? (
            <div className="flex items-center gap-2">
              <Badge variant="outline" className="font-mono text-xs text-primary">
                {truncateHash(actionHash)}
              </Badge>
              <Button type="button" variant="ghost" size="xs" onClick={handleCopyHash}>
                <CopyIcon className="size-3" />
                Copy hash
              </Button>
            </div>
          ) : null}
        </div>
      </CardHeader>

      <CardContent>
        {!diff ? (
          <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
            Run a dry run to preview exact cluster changes and generate an action hash before
            approval.
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {remainingEntries.length > 0 ? (
              <div className="flex flex-wrap gap-2 rounded-lg border bg-background p-4">
                {remainingEntries.map(([key, value]) => (
                  <Badge key={key} variant="outline" className="font-mono text-xs text-muted-foreground">
                    {key}: {typeof value === 'string' || typeof value === 'number' ? String(value) : JSON.stringify(value)}
                  </Badge>
                ))}
              </div>
            ) : null}

            {changes && changes.length > 0 ? (
              <pre className="overflow-x-auto rounded-lg border bg-background p-4 font-mono text-xs">
                {changes.map((line, i) => {
                  const text = String(line)
                  const isRemoved = text.startsWith('-')
                  const isAdded = text.startsWith('+')
                  return (
                    <div
                      key={i}
                      className={cn(
                        isRemoved && 'text-critical',
                        isAdded && 'text-primary',
                        !isRemoved && !isAdded && 'text-foreground',
                      )}
                    >
                      {text}
                    </div>
                  )
                })}
              </pre>
            ) : (
              <pre className="overflow-x-auto rounded-lg border bg-background p-4 font-mono text-xs text-foreground">
                {JSON.stringify(diff, null, 2)}
              </pre>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
