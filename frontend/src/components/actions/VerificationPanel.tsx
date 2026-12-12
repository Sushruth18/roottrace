import { Section, StateNote } from '@/components/layout/Section'
import { Badge } from '@/components/ui/badge'
import { ACTION_STATUS_STYLES, capitalize, formatUtcTimestamp, humanize } from '@/lib/statusStyles'
import type { ActionRecord } from '@/types/api'

function renderValue(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : JSON.stringify(value)
}

function EntryList({ title, entries }: { title: string; entries: [string, unknown][] }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-muted-foreground">{title}</p>
      <dl className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2">
        {entries.map(([key, value]) => (
          <div key={key} className="flex flex-col">
            <dt className="text-xs text-muted-foreground">{humanize(key)}</dt>
            <dd className="break-words text-foreground">{renderValue(value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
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
    <Section
      variant="subsection"
      title="Execution and verification"
      actions={
        <Badge variant="outline" className={ACTION_STATUS_STYLES[action.status]}>
          {capitalize(humanize(action.status))}
        </Badge>
      }
    >
      {!hasOutput ? (
        <StateNote>Nothing has run yet. This fills in after approval and execution.</StateNote>
      ) : (
        <div className="flex flex-col gap-4">
          <dl className="grid grid-cols-2 gap-4 text-sm">
            <div className="flex flex-col">
              <dt className="text-xs text-muted-foreground">Executed at</dt>
              <dd className="text-foreground">{formatUtcTimestamp(action.executed_at ?? null)}</dd>
            </div>
            <div className="flex flex-col">
              <dt className="text-xs text-muted-foreground">Verified at</dt>
              <dd className="text-foreground">{formatUtcTimestamp(action.verified_at ?? null)}</dd>
            </div>
          </dl>

          {resultEntries.length > 0 ? (
            <EntryList title="Executor result" entries={resultEntries} />
          ) : null}

          {verificationEntries.length > 0 ? (
            <EntryList title="Verification checks" entries={verificationEntries} />
          ) : null}
        </div>
      )}
    </Section>
  )
}
