import type { ReactNode } from 'react'

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'

/** Empty, labelled panel that marks where a real component will go. */
export function PlaceholderPanel({
  title,
  note,
  className,
  children,
}: {
  title: string
  note?: string
  className?: string
  children?: ReactNode
}) {
  return (
    <Card className={cn('gap-4', className)}>
      <CardHeader>
        <CardTitle className="text-sm font-medium">{title}</CardTitle>
        {note ? <CardDescription>{note}</CardDescription> : null}
      </CardHeader>
      <CardContent className="flex flex-1 flex-col">
        {children ?? (
          <div className="flex min-h-24 flex-1 items-center justify-center rounded-md border border-dashed text-xs text-muted-foreground">
            Not built yet
          </div>
        )}
      </CardContent>
    </Card>
  )
}
