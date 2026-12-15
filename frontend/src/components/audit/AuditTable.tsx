import { useState } from 'react'
import { ChevronDownIcon, ChevronRightIcon, CopyIcon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { formatUtcTimestamp, humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { AuditActor, AuditLogEntry } from '@/types/api'

// Gemini gets the "proposed" line (dashed): AI output is marked by line style, not colour.
const ACTOR_STYLES: Record<AuditActor, string> = {
  user: 'border-primary text-primary',
  system: 'border-line-strong text-muted-foreground',
  gemini: 'border-dashed border-ink-muted text-foreground',
  executor: 'border-warning text-warning',
}

const ACTOR_LABELS: Record<AuditActor, string> = {
  user: 'User',
  system: 'System',
  gemini: 'Gemini',
  executor: 'Executor',
}

function truncateHash(hash: string | null): string {
  if (!hash) return '—'
  if (hash.length <= 16) return hash
  return `${hash.slice(0, 8)}…${hash.slice(-6)}`
}

function AuditRow({ entry }: { entry: AuditLogEntry }) {
  const [expanded, setExpanded] = useState(false)

  const handleCopyHash = async (hash: string) => {
    try {
      await navigator.clipboard.writeText(hash)
      toast.success('Audit hash copied')
    } catch {
      toast.error('The audit hash was not copied')
    }
  }

  return (
    <>
      <TableRow>
        <TableCell className="text-xs text-muted-foreground">
          {formatUtcTimestamp(entry.at)}
        </TableCell>
        <TableCell>
          <Badge variant="outline" className={cn(ACTOR_STYLES[entry.actor])}>
            {ACTOR_LABELS[entry.actor]}
          </Badge>
        </TableCell>
        <TableCell className="text-sm text-foreground">{humanize(entry.event)}</TableCell>
        <TableCell className="text-sm">
          <span className="text-muted-foreground">{humanize(entry.entity)} </span>
          {entry.entity === 'incident' ? (
            <Link
              to={`/incidents/${entry.entity_id}`}
              translate="no"
              className="text-primary hover:underline"
            >
              {entry.entity_id}
            </Link>
          ) : (
            <span translate="no" className="text-foreground">
              {entry.entity_id}
            </span>
          )}
        </TableCell>
        <TableCell>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={() => setExpanded((prev) => !prev)}
            aria-expanded={expanded}
          >
            {expanded ? <ChevronDownIcon className="size-3" /> : <ChevronRightIcon className="size-3" />}
            {expanded ? 'Hide payload' : 'Show payload'}
          </Button>
        </TableCell>
        <TableCell>
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span title={`Hash ${entry.hash}, previous ${entry.prev_hash ?? 'none'}`}>
              {truncateHash(entry.hash)}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              aria-label="Copy audit hash"
              onClick={() => handleCopyHash(entry.hash)}
            >
              <CopyIcon className="size-3" />
            </Button>
          </div>
        </TableCell>
      </TableRow>
      {expanded ? (
        <TableRow>
          <TableCell colSpan={6} className="p-4 whitespace-normal">
            <div className="flex flex-col gap-2">
              <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs">
                <div className="flex gap-1">
                  <dt className="text-muted-foreground">Entry</dt>
                  <dd className="text-foreground">{entry.id}</dd>
                </div>
                <div className="flex gap-1">
                  <dt className="text-muted-foreground">Previous hash</dt>
                  <dd className="break-all text-foreground">{entry.prev_hash ?? 'none'}</dd>
                </div>
                <div className="flex gap-1">
                  <dt className="text-muted-foreground">Hash</dt>
                  <dd className="break-all text-foreground">{entry.hash}</dd>
                </div>
                {entry.actor_user_id ? (
                  <div className="flex gap-1">
                    <dt className="text-muted-foreground">User</dt>
                    <dd className="text-foreground">{entry.actor_user_id}</dd>
                  </div>
                ) : null}
              </dl>
              <pre className="overflow-x-auto rounded-control border border-line bg-diff-bg p-4 font-mono text-xs text-foreground">
                {JSON.stringify(entry.payload, null, 2)}
              </pre>
            </div>
          </TableCell>
        </TableRow>
      ) : null}
    </>
  )
}

export function AuditTable({ entries }: { entries: AuditLogEntry[] }) {
  return (
    <div className="border-y">
      <Table>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead>Time (UTC)</TableHead>
            <TableHead>Actor</TableHead>
            <TableHead>Event</TableHead>
            <TableHead>Entity</TableHead>
            <TableHead>Payload</TableHead>
            <TableHead>Hash</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {entries.map((entry) => (
            <AuditRow key={entry.id} entry={entry} />
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
