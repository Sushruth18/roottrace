import type { ReactNode } from 'react'

import type { TimelineEntry, TimelineKind } from '@/lib/timeline'

const WALL = 'var(--rt-wall)'
const DRAWN = 'var(--rt-drawn)'

/** An alert's colours, by severity: the alarm on a shaking building, the warning colour, or neither. */
const ALERT = {
  critical: { fill: 'var(--rt-alarm)', stroke: DRAWN },
  warning: { fill: 'var(--rt-warning)', stroke: 'var(--rt-paper)' }, // the drawn black is lost on it in light
  info: { fill: WALL, stroke: DRAWN },
}

/** One shape per kind of event, in the street's outline. The entry's label names the kind; this only repeats it. */
const SHAPES: Record<Exclude<TimelineKind, 'alert'>, ReactNode> = {
  // A parcel: something new was delivered.
  change: (
    <>
      <path d="M5 8H39V38H5z" fill="var(--rt-glow)" />
      <path d="M5 18H39M22 8V18" />
    </>
  ),
  investigation: (
    <>
      {/* Nothing behind the handle, so it takes the text colour: the drawn black is lost at night. */}
      <path d="M27 27L39 39" stroke="var(--rt-ink)" strokeWidth={8} />
      <circle cx="19" cy="19" r="14" fill={WALL} />
    </>
  ),
  review: (
    <>
      <path d="M5 40a17 15 0 0 1 34 0z" fill={WALL} />
      <circle cx="22" cy="14" r="9" fill={WALL} />
    </>
  ),
  // A switch, thrown.
  action: (
    <>
      <path d="M5 5H39V39H5z" fill="var(--rt-awning)" />
      <path d="M14 30L28 14" stroke={WALL} strokeWidth={6} />
      <circle cx="14" cy="30" r="5" fill={WALL} stroke="none" />
    </>
  ),
  check: <path d="M5 5H39V39H5z" fill={WALL} />,
}

/** An entry's mark on the line. A check has a tick only when it passed, and never a green one. */
export function TimelineMark({ entry }: { entry: Pick<TimelineEntry, 'kind' | 'tone'> }) {
  const alert = ALERT[entry.tone ?? 'info']
  return (
    <svg
      viewBox="0 0 44 44"
      width={36}
      height={36}
      aria-hidden="true"
      focusable="false"
      data-mark={entry.kind}
      stroke={DRAWN}
      strokeWidth={4}
      fill="none"
      className="relative shrink-0"
    >
      {entry.kind === 'alert' ? (
        <>
          <circle cx="22" cy="22" r="18" fill={alert.fill} />
          <path d="M22 11V25M22 30V34" stroke={alert.stroke} strokeWidth={5} />
        </>
      ) : (
        SHAPES[entry.kind]
      )}
      {entry.kind === 'check' ? <path d={entry.tone ? 'M14 22H30' : 'M13 22L20 29L32 15'} strokeWidth={5} /> : null}
    </svg>
  )
}
