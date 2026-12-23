import { useEffect, useId, useState } from 'react'

import { INC17 } from '@/landing/inc0017'
import { SPIKE_HALF_WIDTH_PER_HEIGHT } from '@/landing/story'

/**
 * The hero drawing, after the logo: one flat trace that spikes at gateway, order and payment, and a point
 * below the surface, under payment, where it started. Each spike is the logo's spike (same angle), its height
 * the 5xx ratio of that service's HighErrorRate alert in INC-0017, so order's is the tallest. Labels are
 * HTML over the drawing so they stay 13px or more at every width. Rules: DESIGN.md, Landing page.
 *
 * The trace draws itself once, on the first load of the page (not when the reader comes back to it), through
 * a mask; with reduced motion it is simply there.
 */

const W = 600
const H = 320
const SURFACE = 172
const TALLEST = 124
const ORIGIN = { y: 272, r: 8 }
const SPIKES = [
  { service: 'gateway', x: 150 },
  { service: 'order', x: 300 },
  { service: 'payment', x: 450 },
] as const

function ratioOf(service: string): number {
  const row = INC17.alerts.find((a) => a.value.service === service && a.value.ratioPercent !== null)
  if (!row || row.value.ratioPercent === null) throw new Error(`INC-0017 has no 5xx alert for ${service}`)
  return row.value.ratioPercent
}

const loudest = Math.max(...SPIKES.map((s) => ratioOf(s.service)))
const spikes = SPIKES.map((s) => {
  const ratio = ratioOf(s.service)
  const height = (ratio / loudest) * TALLEST
  return { ...s, ratio, apex: SURFACE - height, half: height * SPIKE_HALF_WIDTH_PER_HEIGHT }
})

const trace =
  `M0 ${SURFACE}` +
  spikes.map((s) => ` H${(s.x - s.half).toFixed(1)} L${s.x} ${s.apex.toFixed(1)} L${(s.x + s.half).toFixed(1)} ${SURFACE}`).join('') +
  ` H${W}`

const payment = spikes[2]
const origin = `${INC17.cause.service.value} ${INC17.change.toVersion.value}`

const pct = (n: number) => `${(n / W) * 100}%`
const pctY = (n: number) => `${(n / H) * 100}%`

/** Set once the hero has been shown, so it draws itself on the first load only. */
let drawnOnce = false

export function HeroTrace() {
  const [drawIn] = useState(() => !drawnOnce)
  useEffect(() => {
    drawnOnce = true
  }, [])
  const mask = `${useId().replace(/[^\w-]/g, '')}-draw`
  return (
    <figure className="flex min-w-0 flex-col gap-3">
      <div
        role="img"
        aria-label={`A flat line with three spikes, at gateway, order and payment; order's is the tallest. Below the surface, under payment, a point marked ${origin}: where it started.`}
        className="relative w-full"
        style={{ aspectRatio: `${W} / ${H}` }}
      >
        <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true" focusable="false" className="absolute inset-0 size-full text-foreground">
          {drawIn ? (
            <defs>
              <mask id={mask} maskUnits="userSpaceOnUse" x={0} y={0} width={W} height={H}>
                <path d={trace} className="rt-hero-draw" pathLength={1} fill="none" stroke="white" strokeWidth={16} />
              </mask>
            </defs>
          ) : null}
          <line
            x1={payment.x}
            y1={SURFACE + 6}
            x2={payment.x}
            y2={ORIGIN.y - ORIGIN.r - 6}
            stroke="var(--rt-line-strong)"
            strokeWidth={1.5}
            strokeDasharray="4 5"
            vectorEffect="non-scaling-stroke"
          />
          <path
            d={trace}
            mask={drawIn ? `url(#${mask})` : undefined}
            fill="none"
            stroke="currentColor"
            strokeWidth={3}
            strokeMiterlimit={6}
            strokeLinecap="butt"
            vectorEffect="non-scaling-stroke"
          />
          <circle cx={payment.x} cy={ORIGIN.y} r={ORIGIN.r} fill="var(--rt-link)" />
        </svg>
        <div aria-hidden="true">
          {spikes.map((s) => (
            <span
              key={s.service}
              className="absolute -translate-x-1/2 -translate-y-full pb-2 text-[13px] leading-none font-bold text-foreground sm:text-[15px]"
              style={{ left: pct(s.x), top: pctY(s.apex) }}
            >
              {s.service}
            </span>
          ))}
          <span
            className="absolute -translate-x-full -translate-y-1/2 pr-4 font-mono text-[13px] leading-none font-medium whitespace-nowrap text-foreground sm:text-[15px]"
            style={{ left: pct(payment.x), top: pctY(ORIGIN.y) }}
          >
            {origin}
          </span>
        </div>
      </div>
      <figcaption className="text-[13px] leading-snug text-muted-foreground">
        From {INC17.incident.id.value}. Spike height is the 5xx ratio each service’s alert reported:{' '}
        {spikes
          .slice()
          .sort((a, b) => b.ratio - a.ratio)
          .map((s) => `${s.service} ${s.ratio}%`)
          .join(', ')}
        .
      </figcaption>
    </figure>
  )
}
