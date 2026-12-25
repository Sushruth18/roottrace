import { useId, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

/**
 * A page section: heading, optional one-line description, optional actions.
 * Sections are separated by spacing and one rule line, never boxed in a card.
 * A subsection sits inside a section: h3, no rule of its own.
 */
export function Section({
  title,
  description,
  actions,
  className,
  children,
  variant = 'section',
  landmark = false,
}: {
  title: ReactNode
  description?: ReactNode
  actions?: ReactNode
  className?: string
  children?: ReactNode
  variant?: 'section' | 'subsection'
  /** Name the section by its heading, so it is a landmark a screen reader can jump to. */
  landmark?: boolean
}) {
  const headingId = useId()
  const Heading = variant === 'section' ? 'h2' : 'h3'
  return (
    <section
      aria-labelledby={landmark ? headingId : undefined}
      className={cn(
        'flex flex-col',
        variant === 'section' ? 'gap-4 border-t pt-6 first:border-t-0 first:pt-0' : 'gap-3',
        className,
      )}
    >
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex max-w-prose flex-col gap-1">
          <Heading
            id={headingId}
            className={cn(
              'font-bold text-foreground',
              variant === 'section' ? 'text-base' : 'text-sm',
            )}
          >
            {title}
          </Heading>
          {description ? <p className="text-sm text-muted-foreground">{description}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}

/** Small label above a value or a block of text inside a section. */
export function FieldLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn('text-[13px] font-bold text-muted-foreground', className)}>{children}</p>
}

/** Empty, error and placeholder states: plain text in the flow, no box. */
export function StateNote({
  tone = 'muted',
  children,
  className,
}: {
  tone?: 'muted' | 'critical'
  children: ReactNode
  className?: string
}) {
  return (
    <p
      role={tone === 'critical' ? 'alert' : undefined}
      className={cn(
        'py-4 text-sm',
        tone === 'critical' ? 'text-critical-text' : 'text-muted-foreground',
        className,
      )}
    >
      {children}
    </p>
  )
}

/** "Try again", the same wherever something could not be loaded. It takes the colour of the band it is on. */
export function RetryButton({ onRetry }: { onRetry: () => void }) {
  return (
    <Button type="button" variant="line" size="street" onClick={onRetry}>
      Try again
    </Button>
  )
}

/** A first load that failed: why, and a way to try again. */
export function LoadFailed({
  error,
  fallback,
  onRetry,
  className,
}: {
  error: unknown
  /** Said when the error has no words of its own. */
  fallback: string
  onRetry: () => void
  /** The size of the text around it. */
  className?: string
}) {
  return (
    <div className="flex flex-col items-start gap-4">
      <StateNote tone="critical" className={cn('py-0', className)}>
        {error instanceof Error && error.message ? error.message : fallback}
      </StateNote>
      <RetryButton onRetry={onRetry} />
    </div>
  )
}

/**
 * A refresh failed after the list had loaded: the list stays on screen (it is older, not wrong), and this
 * says so above it, with a way to try again.
 */
export function RefreshFailed({ what, error, onRetry }: { what: string; error: unknown; onRetry: () => void }) {
  const reason = error instanceof Error && error.message ? `: ${error.message}` : '.'
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <StateNote tone="critical" className="py-0">
        Couldn&apos;t refresh the {what}, so what is shown may be out of date{reason}
      </StateNote>
      <RetryButton onRetry={onRetry} />
    </div>
  )
}
