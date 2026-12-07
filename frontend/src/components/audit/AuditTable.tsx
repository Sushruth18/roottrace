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
import { cn } from '@/lib/utils'
import type { AuditActor, AuditLogEntry } from '@/types/api'

const ACTOR_STYLES: Record<AuditActor, string> = {
  user: 'border-primary/50 bg-primary/10 text-primary',
  system: 'border-border bg-muted text-muted-foreground',
  gemini: 'border-ai/50 bg-ai/10 text-ai',
  executor: 'border-warning/50 bg-warning/10 text-warning',
}

function formatUtcTimestamp(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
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
      toast.error('Failed to copy audit hash')
    }
  }

  return (
    <>
      <TableRow>
        <TableCell className="font-mono text-xs text-muted-foreground">
          {formatUtcTimestamp(entry.at)}
        </TableCell>
        <TableCell>
          <Badge variant="outline" className={cn('font-mono text-xs', ACTOR_STYLES[entry.actor])}>
            {entry.actor}
          </Badge>
        </TableCell>
        <TableCell className="font-mono text-xs text-foreground">{entry.event}</TableCell>
        <TableCell className="font-mono text-xs">
          <span className="text-muted-foreground">{entry.entity}: </span>
          {entry.entity === 'incident' ? (
            <Link to={`/incidents/${entry.entity_id}`} className="text-primary hover:underline">
              {entry.entity_id}
            </Link>
          ) : (
            <span className="text-foreground">{entry.entity_id}</span>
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
            {expanded ? 'Hide' : 'Payload'}
          </Button>
        </TableCell>
        <TableCell>
          <div className="flex items-center gap-2 font-mono text-xs text-muted-foreground">
            <span title={`hash: ${entry.hash} | prev: ${entry.prev_hash ?? '—'}`}>
              {truncateHash(entry.hash)}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              aria-label="Copy hash"
              onClick={() => handleCopyHash(entry.hash)}
            >
              <CopyIcon className="size-3" />
            </Button>
          </div>
        </TableCell>
      </TableRow>
      {expanded ? (
        <TableRow>
          <TableCell colSpan={6} className="bg-background p-4 whitespace-normal">
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap gap-4 font-mono text-xs text-muted-foreground">
                <span>id: {entry.id}</span>
                <span>prev_hash: {entry.prev_hash ?? '—'}</span>
                <span>hash: {entry.hash}</span>
                {entry.actor_user_id ? <span>user: {entry.actor_user_id}</span> : null}
              </div>
              <pre className="overflow-x-auto rounded-lg border bg-surface p-4 font-mono text-xs text-foreground">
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
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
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
