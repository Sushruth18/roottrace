import { toast } from 'sonner'

import { Section, StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { humanize } from '@/lib/statusStyles'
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
      toast.error('The action hash was not copied')
    }
  }

  const changes = Array.isArray(diff?.changes) ? (diff.changes as unknown[]) : null
  const remainingEntries = diff
    ? Object.entries(diff).filter(([key]) => key !== 'changes')
    : []

  return (
    <Section
      variant="subsection"
      title="Dry-run diff"
      description="Kubernetes server-side dry-run of the exact change. Approval is bound to this hash."
      actions={
        actionHash ? (
          <div className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground" title={actionHash}>
              Hash {truncateHash(actionHash)}
            </span>
            <Button type="button" variant="ghost" size="xs" onClick={handleCopyHash}>
              Copy hash
            </Button>
          </div>
        ) : null
      }
    >
      {!diff ? (
        <StateNote>
          Request a dry-run to preview the exact cluster change and get an action hash. Approval
          needs both.
        </StateNote>
      ) : (
        <div className="flex flex-col gap-4">
          {remainingEntries.length > 0 ? (
            <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
              {remainingEntries.map(([key, value]) => (
                <div key={key}>
                  <dt className="text-xs text-muted-foreground">{humanize(key)}</dt>
                  <dd className="text-foreground">
                    {typeof value === 'string' || typeof value === 'number'
                      ? String(value)
                      : JSON.stringify(value)}
                  </dd>
                </div>
              ))}
            </dl>
          ) : null}

          {changes && changes.length > 0 ? (
            <pre className="overflow-x-auto rounded-control border border-line bg-diff-bg p-4 font-mono text-xs">
              {changes.map((line, i) => {
                const text = String(line)
                const isRemoved = text.startsWith('-')
                const isAdded = text.startsWith('+')
                return (
                  <div
                    key={i}
                    className={cn(
                      isRemoved && 'text-diff-removed',
                      isAdded && 'font-bold text-diff-added',
                      !isRemoved && !isAdded && 'text-foreground',
                    )}
                  >
                    {text}
                  </div>
                )
              })}
            </pre>
          ) : (
            <pre className="overflow-x-auto rounded-control border border-line bg-diff-bg p-4 font-mono text-xs text-foreground">
              {JSON.stringify(diff, null, 2)}
            </pre>
          )}
        </div>
      )}
    </Section>
  )
}
