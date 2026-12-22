import { Tile } from '@/components/incident/Tile'
import { StateNote } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useLlmCalls } from '@/lib/queries'
import { humanize } from '@/lib/statusStyles'
import { cn } from '@/lib/utils'
import type { LlmCall } from '@/types/api'

interface GeminiCallLogProps {
  investigationId: string
  fallbackCalls: LlmCall[]
  hallucinatedDropped: number | null
  className?: string
}

function formatCost(cost: number | null): string {
  if (cost === null || cost === undefined) return '—'
  return `$${cost.toFixed(4)}`
}

export function GeminiCallLog({
  investigationId,
  fallbackCalls,
  hallucinatedDropped,
  className,
}: GeminiCallLogProps) {
  const { data, isLoading } = useLlmCalls(investigationId)
  const calls = data?.llm_calls ?? fallbackCalls
  const totals = data?.totals ?? {
    calls: calls.length,
    input_tokens: calls.reduce((s, c) => s + (c.input_tokens ?? 0), 0),
    output_tokens: calls.reduce((s, c) => s + (c.output_tokens ?? 0), 0),
    thinking_tokens: calls.reduce((s, c) => s + (c.thinking_tokens ?? 0), 0),
    est_cost_usd: null,
  }

  const dropped = hallucinatedDropped

  return (
    <Tile
      title="Gemini call log"
      className={className}
      meta={
        <span
          className={cn(
            dropped !== null && dropped > 0 ? 'font-bold text-warning-text' : 'text-ink-muted',
          )}
        >
          {dropped === null
            ? 'Dropped citations not reported'
            : `${dropped} hallucinated ${dropped === 1 ? 'citation' : 'citations'} dropped`}
        </span>
      }
    >
      {isLoading && calls.length === 0 ? (
        <StateNote>Loading Gemini calls…</StateNote>
      ) : calls.length === 0 ? (
        <StateNote>No Gemini calls recorded for this investigation.</StateNote>
      ) : (
        <Table scrollLabel="Gemini calls">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Model</TableHead>
              <TableHead>Purpose</TableHead>
              <TableHead>Attempt</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Tokens in / out / thinking</TableHead>
              <TableHead>Latency</TableHead>
              <TableHead>Est. cost</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {calls.map((call) => (
              <TableRow key={call.id} className="hover:bg-transparent">
                <TableCell className="text-sm text-foreground">{call.model}</TableCell>
                <TableCell className="text-sm text-foreground">{humanize(call.purpose)}</TableCell>
                <TableCell className="text-sm text-muted-foreground">{call.attempt}</TableCell>
                <TableCell>
                  <Badge
                    variant="outline"
                    className={cn(
                      call.status === 'ok'
                        ? 'border-line-strong text-ink'
                        : 'border-warning text-warning-text',
                    )}
                  >
                    {humanize(call.status)}
                    {call.http_code !== null ? ` (${call.http_code})` : ''}
                  </Badge>
                </TableCell>
                <TableCell className="text-sm text-muted-foreground">
                  {call.input_tokens ?? '—'} / {call.output_tokens ?? '—'} /{' '}
                  {call.thinking_tokens ?? '—'}
                </TableCell>
                <TableCell className="text-sm text-muted-foreground">
                  {call.latency_ms !== null ? `${call.latency_ms} ms` : '—'}
                </TableCell>
                <TableCell className="text-sm text-muted-foreground">
                  {formatCost(call.est_cost_usd)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
          <TableFooter>
            <TableRow className="hover:bg-transparent">
              <TableCell colSpan={4} className="text-sm text-muted-foreground">
                Total for {totals.calls} {totals.calls === 1 ? 'call' : 'calls'}
              </TableCell>
              <TableCell className="text-sm text-foreground">
                {totals.input_tokens} / {totals.output_tokens} / {totals.thinking_tokens}
              </TableCell>
              <TableCell />
              <TableCell className="text-sm text-foreground">
                {formatCost(totals.est_cost_usd)}
              </TableCell>
            </TableRow>
          </TableFooter>
        </Table>
      )}
    </Tile>
  )
}
