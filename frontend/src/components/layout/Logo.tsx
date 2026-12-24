import { cn } from '@/lib/utils'

/**
 * The Hypocenter mark: a seismic trace with one spike (what people see) and a dot below it (where it started).
 * The trace takes the text colour around it, the dot is always link. Decorative: the name next to it, or the
 * link around it, carries the meaning. Rules: DESIGN.md, Name and logo. Do not redraw the shapes.
 */
export function Logo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" className={cn('size-6 shrink-0', className)}>
      <path
        d="M1.5 12.2H7l5-8.8 5 8.8h5.5"
        fill="none"
        stroke="currentColor"
        strokeWidth={3}
        strokeMiterlimit={6}
        strokeLinecap="butt"
      />
      <circle cx="12" cy="18.4" r="3" fill="var(--rt-link)" />
    </svg>
  )
}
