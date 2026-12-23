import { TRUST_LINES, type TrustLineStyle, type TrustTone } from '@/lib/trustLine'
import { cn } from '@/lib/utils'
import type { HypothesisStatus } from '@/types/api'

const STROKES: Record<TrustTone, string> = {
  muted: 'stroke-ink-muted',
  ink: 'stroke-ink',
  healthy: 'stroke-healthy',
  warning: 'stroke-warning',
  strong: 'stroke-line-strong',
}

const TAG_BORDERS: Record<TrustTone, string> = {
  muted: 'border-ink-muted',
  ink: 'border-ink',
  healthy: 'border-healthy',
  warning: 'border-warning',
  strong: 'border-line-strong',
}

const TAG_WIDTHS: Record<TrustLineStyle['width'], string> = {
  1.5: 'border-[1.5px]',
  2: 'border-2',
  3.5: 'border-[3px]',
}

/**
 * The outline of the answer tile, drawn over it so the dash, width and colour can change.
 * The parent must be positioned and have the tile radius.
 */
export function TrustLine({ status }: { status: HypothesisStatus }) {
  const { width, dashed, tone } = TRUST_LINES[status]
  return (
    <svg
      aria-hidden="true"
      data-trust={status}
      className="pointer-events-none absolute inset-0 z-10 size-full overflow-visible"
    >
      <rect
        fill="none"
        strokeWidth={width}
        strokeDasharray={dashed ? '9 7' : '9 0'}
        // rt-trust-line: the dashes close over --rt-dur-land when the status changes (index.css).
        className={cn('rt-trust-line', STROKES[tone])}
        style={{
          x: '1.5px',
          y: '1.5px',
          width: 'calc(100% - 3px)',
          height: 'calc(100% - 3px)',
          rx: 'calc(var(--radius-tile, 18px) - 1px)',
        }}
      />
    </svg>
  )
}

/** The state's name with the same line style, so colour is never the only signal. */
export function StatusTag({ status }: { status: HypothesisStatus }) {
  const { label, width, dashed, tone, mutedText } = TRUST_LINES[status]
  return (
    <span
      className={cn(
        'inline-flex h-6.5 items-center rounded-chip px-2.5 text-[13px] font-bold whitespace-nowrap',
        TAG_WIDTHS[width],
        TAG_BORDERS[tone],
        dashed ? 'border-dashed' : 'border-solid',
        mutedText ? 'text-ink-muted' : 'text-ink',
      )}
    >
      {label}
    </span>
  )
}
