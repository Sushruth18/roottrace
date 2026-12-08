import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import type { ActionRecord, ActionStatus } from '@/types/api'

const VERIFICATION_BADGE_STYLES: Partial<Record<ActionStatus, string>> = {
  verified: 'border-healthy/50 bg-healthy/10 text-healthy',
  verification_failed: 'border-critical/50 bg-critical/10 text-critical',
  failed: 'border-critical/50 bg-critical/10 text-critical',
  executed: 'border-primary/50 bg-primary/10 text-primary',
}

function formatUtcTimestamp(iso: string | null): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z'
}

export function VerificationPanel({ action }: { action: ActionRecord }) {
  const resultEntries = action.result ? Object.entries(action.result) : []
  const verificationEntries = action.verification ? Object.entries(action.verification) : []
  const hasOutput =
    Boolean(action.executed_at) ||
    Boolean(action.verified_at) ||
    resultEntries.length > 0 ||
    verificationEntries.length > 0

  return (
    <Card className="gap-4">
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="space-y-2">
            <CardTitle className="text-sm font-medium">Execution &amp; verification</CardTitle>
            <CardDescription>
              Post-execution telemetry checks confirming recovery after human approval.
            </CardDescription>
          </div>
          <Badge
            variant="outline"
            className={cn(
              'font-mono text-xs',
              VERIFICATION_BADGE_STYLES[action.status] ?? 'border-border text-muted-foreground',
            )}
          >
            {action.status}
          </Badge>
        </div>
      </CardHeader>

      <CardContent>
        {!hasOutput ? (
          <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
            Waiting for action approval and execution.
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-4 rounded-lg border bg-background p-4 text-xs">
              <div className="space-y-2">
                <p className="text-muted-foreground">Executed at</p>
                <p className="font-mono text-foreground">
                  {formatUtcTimestamp(action.executed_at ?? null)}
                </p>
              </div>
              <div className="space-y-2">
                <p className="text-muted-foreground">Verified at</p>
                <p className="font-mono text-foreground">
                  {formatUtcTimestamp(action.verified_at ?? null)}
                </p>
              </div>
            </div>

            {resultEntries.length > 0 ? (
              <div className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground">Executor result</p>
                <div className="grid gap-2 rounded-lg border bg-background p-4 sm:grid-cols-2">
                  {resultEntries.map(([key, value]) => (
                    <div key={key} className="space-y-2 text-xs">
                      <p className="font-mono text-muted-foreground">{key}</p>
                      <p className="font-mono text-foreground">
                        {typeof value === 'string' || typeof value === 'number'
                          ? String(value)
                          : JSON.stringify(value)}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            {verificationEntries.length > 0 ? (
              <div className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground">Verification checks</p>
                <div className="grid gap-2 rounded-lg border bg-background p-4 sm:grid-cols-2">
                  {verificationEntries.map(([key, value]) => (
                    <div key={key} className="space-y-2 text-xs">
                      <p className="font-mono text-muted-foreground">{key}</p>
                      <p className="font-mono text-foreground">
                        {typeof value === 'string' || typeof value === 'number'
                          ? String(value)
                          : JSON.stringify(value)}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
