import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { actorName, type AuditFieldErrors, type AuditFilterKey, type AuditUrlFilters } from '@/lib/auditView'
import { cn } from '@/lib/utils'
import { AUDIT_ACTORS } from '@/types/domain'

const DEBOUNCE_MS = 350
const ALL_ACTORS = 'all'
const FIELD = 'h-11.5 rounded-chip border-2 border-current bg-paper px-3.5 text-base'

/**
 * A text field that follows the URL but writes to it only after typing pauses. When the URL changes from
 * outside (Clear filters, the back button) the field takes the new value.
 */
function useDebouncedField(urlValue: string, commit: (value: string) => void) {
  const [draft, setDraft] = useState(urlValue)
  const [settled, setSettled] = useState(urlValue) // the URL value this field last agreed with
  if (urlValue !== settled) {
    setSettled(urlValue)
    setDraft(urlValue)
  }

  const commitRef = useRef(commit)
  useEffect(() => {
    commitRef.current = commit
  })

  useEffect(() => {
    if (draft.trim() === urlValue) return
    const timer = setTimeout(() => {
      setSettled(draft.trim())
      commitRef.current(draft)
    }, DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [draft, urlValue])

  return [draft, setDraft] as const
}

function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string
  label: string
  hint?: string
  error?: string
  children: (describedBy: string | undefined) => React.ReactNode
}) {
  const hintId = hint ? `${id}-hint` : undefined
  const errorId = error ? `${id}-error` : undefined
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={id} className="text-[15px] font-bold">
        {label}
      </Label>
      {children(describedBy)}
      {error ? (
        <p id={errorId} className="text-base text-critical-text">
          {error}
        </p>
      ) : null}
      {hint ? (
        <p id={hintId} className="text-[14px] text-ink-muted">
          {hint}
        </p>
      ) : null}
    </div>
  )
}

function TextFilter({
  name,
  label,
  hint,
  placeholder,
  value,
  error,
  onCommit,
}: {
  name: AuditFilterKey
  label: string
  hint: string
  placeholder?: string
  value: string
  error?: string
  onCommit: (key: AuditFilterKey, value: string) => void
}) {
  const [draft, setDraft] = useDebouncedField(value, (next) => onCommit(name, next))
  const id = `audit-filter-${name}`
  return (
    <Field id={id} label={label} hint={hint} error={error}>
      {(describedBy) => (
        <Input
          id={id}
          className={FIELD}
          value={draft}
          placeholder={placeholder}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          onChange={(e) => setDraft(e.target.value)}
        />
      )}
    </Field>
  )
}

/**
 * Who (actor), what (entity), search and since. Actor is a closed set in the backend (a database constraint), so its menu
 * is complete; entity is free text, so it is a text field and is not filled from the rows loaded so far.
 */
export function AuditFilters({
  filters,
  errors,
  onChange,
  onClear,
}: {
  filters: AuditUrlFilters
  errors: AuditFieldErrors | null
  onChange: (key: AuditFilterKey, value: string) => void
  onClear: () => void
}) {
  const firstField = useRef<HTMLButtonElement>(null)
  const actor = filters.actor ?? ALL_ACTORS
  const knownActor = actor === ALL_ACTORS || (AUDIT_ACTORS as readonly string[]).includes(actor) // a URL may name any actor
  const anyFilter = Object.keys(filters).length > 0

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 min-[500px]:grid-cols-2 min-[901px]:grid-cols-4">
        <Field id="audit-filter-actor" label="Who" error={errors?.actor}>
          {(describedBy) => (
            <Select value={actor} onValueChange={(next) => onChange('actor', next === ALL_ACTORS ? '' : next)}>
              <SelectTrigger
                ref={firstField}
                id="audit-filter-actor"
                className={cn(FIELD, 'w-full data-[size=default]:h-11.5')}
                aria-invalid={errors?.actor ? true : undefined}
                aria-describedby={describedBy}
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_ACTORS}>Everyone</SelectItem>
                {AUDIT_ACTORS.map((name) => (
                  <SelectItem key={name} value={name}>
                    {actorName(name)}
                  </SelectItem>
                ))}
                {knownActor ? null : <SelectItem value={actor}>{actor}</SelectItem>}
              </SelectContent>
            </Select>
          )}
        </Field>
        <TextFilter
          name="entity"
          label="What"
          placeholder="For example action"
          hint="The entity's exact name"
          value={filters.entity ?? ''}
          error={errors?.entity}
          onCommit={onChange}
        />
        <TextFilter
          name="q"
          label="Search"
          placeholder="Event, ID or text"
          hint="In the event, entity ID or payload"
          value={filters.q ?? ''}
          error={errors?.q}
          onCommit={onChange}
        />
        <TextFilter
          name="since"
          label="Since (IST)"
          placeholder="2026-12-13"
          hint="A day, or a time: 2026-12-13T13:00"
          value={filters.since ?? ''}
          error={errors?.since}
          onCommit={onChange}
        />
      </div>
      {anyFilter ? (
        <div>
          <Button
            type="button"
            variant="line"
            size="street"
            onClick={() => {
              onClear()
              // This button goes with the filters: on to the first of them.
              firstField.current?.focus()
            }}
          >
            Clear filters
          </Button>
        </div>
      ) : null}
    </div>
  )
}
