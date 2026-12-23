import { useId, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

/**
 * A full-width strip of the landing page, holding the 1180px column. `tile` puts it on the white tile surface
 * with a rule above and below (the rhythm of the page: floor, tile, floor); `rule` draws a rule at the top of
 * the column instead, between two strips on the floor. Never a card: the band runs edge to edge.
 */
export function Band({
  tile = false,
  rule = false,
  className,
  children,
}: {
  tile?: boolean
  rule?: boolean
  className?: string
  children: ReactNode
}) {
  return (
    <div className={cn('w-full', tile && 'border-y bg-tile')}>
      <div className="mx-auto max-w-[1180px] px-6 max-sm:px-4">
        <div className={cn('py-12 max-sm:py-10', rule && 'border-t', className)}>{children}</div>
      </div>
    </div>
  )
}

/**
 * A landing page section: an h2 at the h1 role's size, then its content. Named by its heading, so it is a
 * region a screen reader can jump to. `quietTitle` sets the heading as a small label, for a section whose
 * content is itself the statement.
 */
export function LandingSection({
  id,
  title,
  quietTitle = false,
  className,
  children,
}: {
  id?: string
  title: string
  quietTitle?: boolean
  className?: string
  children: ReactNode
}) {
  const headingId = useId()
  return (
    <section id={id} aria-labelledby={headingId} className={cn('flex min-w-0 flex-col gap-6', className)}>
      <h2
        id={headingId}
        className={quietTitle ? 'text-[15px] leading-snug font-bold text-muted-foreground' : 'type-h1 text-foreground'}
      >
        {title}
      </h2>
      {children}
    </section>
  )
}

/** Body text at reading width. */
export function Prose({ className, children }: { className?: string; children: ReactNode }) {
  return <p className={cn('max-w-prose text-[15px] leading-normal text-foreground', className)}>{children}</p>
}
