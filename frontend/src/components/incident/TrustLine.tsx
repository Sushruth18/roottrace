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
 * The trust line under the answer's service name: its dash, width and colour say how far the answer can be trusted.
 * `closing`: the answer has just arrived, so a solid line starts dashed and closes once.
 */
export function TrustLine({ status, closing = false }: { status: HypothesisStatus; closing?: boolean }) {
  const { width, dashed, tone } = TRUST_LINES[status]
  return (
    <svg aria-hidden="true" data-trust={status} focusable="false" className="block h-1 w-full overflow-visible">
      <line
        x1="0"
        x2="100%"
        y1="2"
        y2="2"
        strokeWidth={width}
        strokeDasharray={dashed ? '9 7' : '9 0'}
        // rt-trust-line: the dashes close over --rt-dur-land when the status changes (index.css).
        className={cn('rt-trust-line', STROKES[tone], closing && !dashed && 'rt-trust-close')}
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
        'inline-flex h-7 items-center rounded-[4px] px-2.5 text-[14px] font-bold whitespace-nowrap',
        TAG_WIDTHS[width],
        TAG_BORDERS[tone],
        // Not `border-solid`: here that is the --rt-solid colour, not a line style.
        dashed && 'border-dashed',
        mutedText ? 'text-ink-muted' : 'text-ink',
      )}
    >
      {label}
    </span>
  )
}
