import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

/** A tile of the incident board, the only place tiles are used (DESIGN.md). */
export function Tile({
  title,
  meta,
  className,
  children,
  evidenceHeading,
}: {
  title: string
  meta?: ReactNode
  className?: string
  children?: ReactNode
  /** Focus lands on this heading when the drawer's opener has left the page. */
  evidenceHeading?: boolean
}) {
  return (
    <section
      aria-label={title}
      className={cn(
        'min-w-0 rounded-tile border border-line bg-tile p-6 transition-shadow duration-[160ms] hover:shadow-raise',
        className,
      )}
    >
      <div className="mb-3.5 flex flex-wrap items-baseline justify-between gap-3">
        <h2
          data-evidence-heading={evidenceHeading || undefined}
          className="text-[15px] leading-[1.3] font-bold text-ink"
        >
          {title}
        </h2>
        {meta ? <div className="text-[13px] text-ink-muted">{meta}</div> : null}
      </div>
      {children}
    </section>
  )
}
