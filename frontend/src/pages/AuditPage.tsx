import { useState } from 'react'
import { ShieldAlertIcon, ShieldCheckIcon } from 'lucide-react'
import { toast } from 'sonner'

import { AuditTable } from '@/components/audit/AuditTable'
import { PageHeader } from '@/components/layout/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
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
        toast.info('Audit verification endpoint is not yet available on backend')
        return
      }
      setVerifyResult(result)
      if (result.valid) {
        toast.success(`Hash chain valid (${result.checked_entries} entries)`)
      } else {
        toast.error(`Hash chain broken at entry #${result.broken_at_id ?? '?'}`)
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to verify audit chain')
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
                  'font-mono text-xs',
                  verifyResult.valid
                    ? 'border-healthy/50 bg-healthy/10 text-healthy'
                    : 'border-critical/50 bg-critical/10 text-critical',
                )}
              >
                {verifyResult.valid ? (
                  <ShieldCheckIcon className="size-3" />
                ) : (
                  <ShieldAlertIcon className="size-3" />
                )}
                {verifyResult.valid
                  ? `Verified (${verifyResult.checked_entries})`
                  : `Broken at #${verifyResult.broken_at_id ?? '?'}`}
              </Badge>
            ) : null}
            <Button
              type="button"
              variant="outline"
              onClick={handleVerify}
              disabled={verifyMutation.isPending || entries === null}
            >
              {verifyMutation.isPending ? 'Verifying...' : 'Verify Hash Chain'}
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
                {actor}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Input
          aria-label="Search audit events or entities"
          placeholder="Search event, entity, ID, or payload..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="max-w-sm"
        />
      </div>

      {isLoading ? (
        <div className="flex flex-col gap-4">
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      ) : isError ? (
        <Card>
          <CardContent className="p-6 text-sm text-critical">
            {error instanceof Error ? error.message : 'Failed to load audit log.'}
          </CardContent>
        </Card>
      ) : entries === null || entries === undefined ? (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground">
            Audit log endpoint is not yet available on backend.
          </CardContent>
        </Card>
      ) : entries.length === 0 ? (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground">
            No audit log entries match the current filters.
          </CardContent>
        </Card>
      ) : (
        <AuditTable entries={entries} />
      )}
    </>
  )
}
