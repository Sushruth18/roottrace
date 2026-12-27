import { useLayoutEffect, useRef } from 'react'

import { END_CRACK, END_STAR, NARROW_CRACK, WIDE_BRANCHES, WIDE_CRACK } from '@/components/landing/crackPaths'

/** How far down the window the light has reached the crack. */
const LIT_AT = 0.62

function CrackDrawing({ fill }: { fill: string }) {
  return (
    <>
      <svg className="land-crack-wide" viewBox="0 0 1280 1560" preserveAspectRatio="none" fill={fill} focusable="false">
        <path d={WIDE_CRACK} />
        <path d={WIDE_BRANCHES} />
      </svg>
      <svg className="land-crack-narrow" viewBox="0 0 390 1000" preserveAspectRatio="none" fill={fill} focusable="false">
        <path d={NARROW_CRACK} />
      </svg>
    </>
  )
}

/**
 * The crack behind the three layers: a dark copy, and a yellow one on top, clipped to as far as the reader has
 * scrolled. The scroll handler writes only clip-path, straight to the element, so scrolling renders nothing.
 * With reduced motion landing.css overrides the clip and the crack is fully lit.
 */
export function Crack() {
  const box = useRef<HTMLDivElement>(null)
  const lit = useRef<HTMLDivElement>(null)

  // Before the first paint, or the crack would flash fully lit for a frame.
  useLayoutEffect(() => {
    const follow = () => {
      if (!box.current || !lit.current) return
      const { top, height } = box.current.getBoundingClientRect()
      const wholePageFits = window.innerHeight >= document.documentElement.scrollHeight - 4
      const share = height > 0 ? (window.innerHeight * LIT_AT - top) / height : 0
      const reached = wholePageFits ? 1 : Math.min(1, Math.max(0, share))
      lit.current.style.clipPath = `inset(0 0 ${(1 - reached) * 100}% 0)`
    }
    follow()
    window.addEventListener('scroll', follow, { passive: true })
    window.addEventListener('resize', follow)
    return () => {
      window.removeEventListener('scroll', follow)
      window.removeEventListener('resize', follow)
    }
  }, [])

  return (
    <div ref={box} className="land-crack" aria-hidden="true">
      <CrackDrawing fill="var(--rt-land-drawn)" />
      <div ref={lit} className="land-crack-lit" data-crack-lit="">
        <CrackDrawing fill="var(--rt-land-glow)" />
      </div>
    </div>
  )
}

/** The closing scene's crack, over the three thin layers. landing.css heals it from the bottom up. */
export function EndCrack() {
  return (
    <svg className="land-end-crack" viewBox="0 0 120 252" preserveAspectRatio="none" fill="var(--rt-land-glow)" focusable="false">
      <path d={END_CRACK} />
      <path d={END_STAR} transform="translate(60 210)" />
    </svg>
  )
}
