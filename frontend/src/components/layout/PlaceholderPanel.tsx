import type { ReactNode } from 'react'

import { Section, StateNote } from '@/components/layout/Section'

/** Labelled section that marks where a real component will go. */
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
    <Section title={title} description={note} className={className}>
      {children ?? <StateNote>Not built yet.</StateNote>}
    </Section>
  )
}
