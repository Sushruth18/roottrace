import type { ReactNode } from 'react'

import { pageTitle } from '@/lib/pageTitle'

/** Page heading; also sets the browser tab title (React 19 hoists <title>). */
export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string
  subtitle?: string
  actions?: ReactNode
}) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <title>{pageTitle(title)}</title>
      <div className="flex max-w-prose flex-col gap-1">
        <h1 className="text-2xl font-bold text-foreground">{title}</h1>
        {subtitle ? <p className="text-sm text-muted-foreground">{subtitle}</p> : null}
      </div>
      {actions}
    </div>
  )
}
