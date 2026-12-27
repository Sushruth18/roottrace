import { useEffect, useRef, type ReactNode } from 'react'

import { Crack } from '@/components/landing/Crack'
import { STAR } from '@/components/landing/crackPaths'
import { errorPercent } from '@/landing/facts'
import { PRODUCT_NAME } from '@/lib/brand'

const INK = 'var(--rt-land-drawn)'
const WALL = 'var(--rt-land-wall)'

function Icon({ width, children }: { width: number; children: ReactNode }) {
  return (
    <svg viewBox="16 0 128 120" width={width} className="h-auto flex-none" stroke={INK} strokeWidth={5} aria-hidden="true" focusable="false">
      {children}
    </svg>
  )
}

function Part({ name, percent, icon }: { name: string; percent: number; icon: ReactNode }) {
  return (
    <div className="land-part">
      <Icon width={92}>{icon}</Icon>
      <div>
        <div className="text-[28px] leading-[1.15] font-extrabold">{name}</div>
        <div className="leading-[1.35]">Failing {percent}% of the time</div>
      </div>
    </div>
  )
}

/**
 * The star on Payments swells a few times when the reader reaches it, then stops for good (landing.css). The
 * attribute is written straight to the element: nothing here renders again.
 */
function useBeatOnce() {
  const star = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = star.current
    if (!element || typeof IntersectionObserver === 'undefined') return
    const seen = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return
        element.dataset.beat = ''
        seen.disconnect()
      },
      { threshold: 0.4 },
    )
    seen.observe(element)
    return () => seen.disconnect()
  }, [])
  return star
}

/** The way down: front door, Orders, Payments, with one crack behind all three. */
export function Layers() {
  const star = useBeatOnce()
  return (
    <div id="down" className="land-on-dark relative">
      <section className="land-layer-1">
        <div className="land-col land-layer-row">
          <div className="land-stack">
            <h2 className="land-title">The front door is shaking.</h2>
            <p className="land-lead">
              It lets every visitor in, so this is where they feel it. But look down. The crack keeps going.
            </p>
          </div>
          <Part
            name="Front door"
            percent={errorPercent('gateway')}
            icon={
              <>
                <path d="M52 12h56v96H52z" fill={WALL} />
                <path d="M96 62v6M30 108h100" />
              </>
            }
          />
        </div>
      </section>
      <section className="land-layer-2">
        <div className="land-col land-layer-row">
          <div className="land-stack">
            <h2 className="land-title">Orders is shaking the hardest.</h2>
            <p className="land-lead">
              So it looks like the cause. But Orders relies on Payments to charge the card, and the crack gets wider
              down there.
            </p>
          </div>
          <Part
            name="Orders"
            percent={errorPercent('order')}
            icon={
              <>
                <path d="M44 22h72v90H44z" fill={WALL} />
                <path d="M64 12h32v18H64z" fill="var(--rt-land-glow)" />
                <path d="M60 52h40M60 70h40M60 88h24" />
              </>
            }
          />
        </div>
      </section>
      <section className="land-layer-3">
        <div className="land-col land-layer-row">
          <div className="land-stack">
            <h2 className="land-title">It started at Payments.</h2>
            <p className="land-lead">
              Payments broke, and everything above it cracked. In an earthquake, the point deep below where it begins is
              called the <b className="text-(--rt-land-glow)">{PRODUCT_NAME.toLowerCase()}</b>. That’s where our name
              comes from.
            </p>
          </div>
          <div ref={star} className="land-star">
            <svg className="land-throb" viewBox="-200 -200 400 400" aria-hidden="true" focusable="false">
              <path d={STAR} fill="var(--rt-land-glow)" />
            </svg>
            <div className="land-star-label">
              <Icon width={112}>
                <path d="M22 28h116v72H22z" fill={WALL} />
                <path d="M22 40h116v14H22z" fill={INK} stroke="none" />
                <path d="M38 80h34" />
              </Icon>
              <div className="text-[30px] leading-[1.15] font-extrabold">Payments</div>
              <div className="max-w-[9em] text-[17px] leading-[1.3]">Most likely where it started</div>
            </div>
          </div>
        </div>
      </section>
      <Crack />
    </div>
  )
}
