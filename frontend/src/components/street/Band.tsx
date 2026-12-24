import type { ComponentProps, ReactNode, Ref } from 'react'

import type { BandTone } from '@/lib/pageBand'
import { cn } from '@/lib/utils'

/**
 * A full-width strip of one flat colour. What is inside takes the band's text, link and focus ring colours
 * (street.css). `ground` ends it on the black ground line, for the band a drawing stands on.
 */
export function Band({
  tone,
  ground = false,
  as: Tag = 'div',
  className,
  children,
  ref,
  ...props
}: {
  tone: BandTone
  ground?: boolean
  as?: 'div' | 'section' | 'header'
  children?: ReactNode
  ref?: Ref<HTMLElement>
} & Omit<ComponentProps<'div'>, 'ref'>) {
  return (
    <Tag
      ref={ref as Ref<HTMLDivElement>}
      data-band={tone}
      data-ground={ground ? '' : undefined}
      className={cn('relative', className)}
      {...props}
    >
      {children}
    </Tag>
  )
}

/** The column everything on a band sits in. */
export function StreetColumn({ className, children }: { className?: string; children?: ReactNode }) {
  return <div className={cn('street-column', className)}>{children}</div>
}
