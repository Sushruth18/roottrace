import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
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
import { cn } from '@/lib/utils'
import type { LlmCall } from '@/types/api'

interface GeminiCallLogProps {
  investigationId: string
  fallbackCalls: LlmCall[]
  hallucinatedDropped: number | null
}

function formatCost(cost: number | null): string {
  if (cost === null || cost === undefined) return '—'
  return `$${cost.toFixed(4)}`
}

export function GeminiCallLog({
  investigationId,
  fallbackCalls,
  hallucinatedDropped,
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

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="space-y-2">
            <CardTitle className="text-sm font-medium">Gemini call log</CardTitle>
            <CardDescription>
              Model attempts, token counts, latency, and dropped ungrounded citations.
            </CardDescription>
          </div>
          <Badge
            variant="outline"
            className={cn(
              'font-mono text-xs',
              hallucinatedDropped !== null && hallucinatedDropped > 0
                ? 'border-warning/50 bg-warning/10 text-warning'
                : 'border-border text-muted-foreground',
            )}
          >
            Hallucinated citations dropped: {hallucinatedDropped ?? '—'}
          </Badge>
        </div>
      </CardHeader>

      <CardContent>
        {isLoading && calls.length === 0 ? (
          <Skeleton className="h-24 w-full" />
        ) : calls.length === 0 ? (
          <p className="text-sm text-muted-foreground">No Gemini calls recorded for this investigation.</p>
        ) : (
          <div className="rounded-lg border bg-background">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Model</TableHead>
                  <TableHead>Purpose</TableHead>
                  <TableHead>Attempt</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>In / Out / Think</TableHead>
                  <TableHead>Latency</TableHead>
                  <TableHead>Est. cost</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {calls.map((call) => (
                  <TableRow key={call.id}>
                    <TableCell>
                      <Badge variant="outline" className="border-ai/50 font-mono text-xs text-ai">
                        {call.model}
                      </Badge>
                    </TableCell>
                    <TableCell className="font-mono text-xs text-foreground">{call.purpose}</TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      #{call.attempt}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant="outline"
                        className={cn(
                          'font-mono text-xs',
                          call.status === 'ok'
                            ? 'border-primary/40 text-primary'
                            : 'border-warning/50 text-warning',
                        )}
                      >
                        {call.status}
                        {call.http_code !== null ? ` (${call.http_code})` : ''}
                      </Badge>
                    </TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {call.input_tokens ?? '—'} / {call.output_tokens ?? '—'} /{' '}
                      {call.thinking_tokens ?? '—'}
                    </TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {call.latency_ms !== null ? `${call.latency_ms}ms` : '—'}
                    </TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {formatCost(call.est_cost_usd)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
              <TableFooter>
                <TableRow>
                  <TableCell colSpan={4} className="font-mono text-xs text-muted-foreground">
                    Totals ({totals.calls} {totals.calls === 1 ? 'call' : 'calls'})
                  </TableCell>
                  <TableCell className="font-mono text-xs text-foreground">
                    {totals.input_tokens} / {totals.output_tokens} / {totals.thinking_tokens}
                  </TableCell>
                  <TableCell />
                  <TableCell className="font-mono text-xs text-foreground">
                    {formatCost(totals.est_cost_usd)}
                  </TableCell>
                </TableRow>
              </TableFooter>
            </Table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
