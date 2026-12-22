import { useId, type ReactNode } from 'react'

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
