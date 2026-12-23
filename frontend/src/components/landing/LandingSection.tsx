import { useId, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

/**
 * A landing page section: a rule, an h2 at the h1 role's size, then its content. Named by its heading, so it
 * is a region a screen reader can jump to. Never boxed in a tile.
 */
export function LandingSection({
  id,
  title,
  className,
  children,
}: {
  id?: string
  title: string
  className?: string
  children: ReactNode
}) {
  const headingId = useId()
  return (
    <section id={id} aria-labelledby={headingId} className={cn('flex flex-col gap-8 border-t py-16 max-sm:py-12', className)}>
      <h2 id={headingId} className="type-h1 text-foreground">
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
