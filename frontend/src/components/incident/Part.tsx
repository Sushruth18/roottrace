import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

/** A part under a band's heading on an incident's page: a rule, an h3, and what belongs to it. */
export function Part({
  title,
  titleId,
  meta,
  className,
  children,
}: {
  title: string
  /** For something else that this heading names. */
  titleId?: string
  meta?: ReactNode
  className?: string
  children?: ReactNode
}) {
  return (
    <section aria-label={title} className={cn('min-w-0 border-t-3 border-current pt-4', className)}>
      <div className="mb-3.5 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1.5">
        <h3 id={titleId} className="type-street-part wrap-anywhere">{title}</h3>
        {meta ? <div className="text-[14px] text-ink-muted">{meta}</div> : null}
      </div>
      {children}
    </section>
  )
}
