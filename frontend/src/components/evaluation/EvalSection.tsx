import { useId, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

/** A named part of the Evaluation page, inside a band: heading, one-line description, controls, content. */
export function EvalSection({
  title,
  description,
  actions,
  className,
  children,
}: {
  title: string
  description?: string
  actions?: ReactNode
  className?: string
  children?: ReactNode
}) {
  const id = useId()
  return (
    <section aria-labelledby={id} className={cn('min-w-0', className)}>
      <div className="mb-5.5 flex flex-wrap items-center justify-between gap-x-8 gap-y-4">
        <div className="flex min-w-0 max-w-[44em] flex-col gap-2.5">
          <h2 id={id} className="type-street-heading">
            {title}
          </h2>
          {description ? <p className="text-base">{description}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}
