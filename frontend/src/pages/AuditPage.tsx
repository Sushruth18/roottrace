import { useState } from 'react'
import { ShieldAlertIcon, ShieldCheckIcon } from 'lucide-react'
import { toast } from 'sonner'

import { AuditTable } from '@/components/audit/AuditTable'
import { PageHeader } from '@/components/layout/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { StateNote } from '@/components/layout/Section'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { useAuditLog, useVerifyAuditChain } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type { AuditActor, AuditVerifyResult } from '@/types/api'
import { AUDIT_ACTORS } from '@/types/domain'

type ActorFilter = 'all' | AuditActor

export function AuditPage() {
  const [actorFilter, setActorFilter] = useState<ActorFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [verifyResult, setVerifyResult] = useState<AuditVerifyResult | null>(null)

  const trimmedQuery = searchQuery.trim()
  const { data: entries, isLoading, isError, error } = useAuditLog({
    actor: actorFilter === 'all' ? undefined : actorFilter,
    q: trimmedQuery || undefined,
  })
  const verifyMutation = useVerifyAuditChain()

  const handleVerify = async () => {
    try {
      const result = await verifyMutation.mutateAsync()
      if (result === null) {
        toast.info('The backend cannot check the hash chain yet')
        return
      }
      setVerifyResult(result)
      if (result.valid) {
        toast.success(`Hash chain intact across ${result.checked_entries} entries`)
      } else {
        toast.error(`Hash chain broken at entry ${result.broken_at_id ?? 'unknown'}`)
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'The hash chain check did not run')
    }
  }

  return (
    <>
      <PageHeader
        title="Audit"
        subtitle="Every review, approval and action, with who and when."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {verifyResult ? (
              <Badge
                variant="outline"
                className={cn(
                  verifyResult.valid
                    ? 'border-line-strong text-foreground'
                    : 'border-critical text-critical',
                )}
              >
                {verifyResult.valid ? (
                  <ShieldCheckIcon className="size-3" />
                ) : (
                  <ShieldAlertIcon className="size-3" />
                )}
                {verifyResult.valid
                  ? `Intact, ${verifyResult.checked_entries} entries`
                  : `Broken at entry ${verifyResult.broken_at_id ?? 'unknown'}`}
              </Badge>
            ) : null}
            <Button
              type="button"
              variant="outline"
              onClick={handleVerify}
              disabled={verifyMutation.isPending || entries === null}
            >
              {verifyMutation.isPending ? 'Checking hash chain…' : 'Check hash chain'}
            </Button>
          </div>
        }
      />

      <div className="mb-6 flex flex-wrap items-center gap-4">
        <Select
          value={actorFilter}
          onValueChange={(value) => setActorFilter(value as ActorFilter)}
        >
          <SelectTrigger aria-label="Filter audit by actor" className="w-44">
            <SelectValue placeholder="All actors" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All actors</SelectItem>
            {AUDIT_ACTORS.map((actor) => (
              <SelectItem key={actor} value={actor}>
                {actor.charAt(0).toUpperCase() + actor.slice(1)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Input
          aria-label="Search audit events or entities"
          placeholder="Search events, entities, IDs and payloads"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="max-w-sm"
        />
      </div>

      {isLoading ? (
        <div className="flex flex-col gap-4">
          <p className="text-sm text-muted-foreground">Loading audit log…</p>
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'The audit log could not be loaded.'}
        </StateNote>
      ) : entries === null || entries === undefined ? (
        <StateNote>The backend does not serve the audit log yet.</StateNote>
      ) : entries.length === 0 ? (
        <StateNote>No audit entries match these filters.</StateNote>
      ) : (
        <AuditTable entries={entries} />
      )}
    </>
  )
}
