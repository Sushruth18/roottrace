import type { ReactNode } from 'react'

import { LABEL_TONES, type LabelTone } from '@/components/street/labelTones'
import { cn } from '@/lib/utils'

/** A short tag on a dark card or a band: severity or status. */
export function Label({ tone, children }: { tone: LabelTone; children: ReactNode }) {
  return (
    <span
      className={cn(
        'inline-block rounded-[4px] border-2 px-2.25 py-0.5 text-[14px] leading-[1.4] font-bold whitespace-nowrap',
        LABEL_TONES[tone],
      )}
    >
      {children}
    </span>
  )
}
