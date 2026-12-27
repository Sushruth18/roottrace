import { END_CRACK, END_STAR } from '@/components/street/repairCrack'

const DRAWN = 'var(--rt-drawn)'
const WALL = 'var(--rt-wall)'
const GLOW = 'var(--rt-glow)'
const AWNING = 'var(--rt-awning)'
const ALARM = 'var(--rt-alarm)'

const AWNINGS = [52, 104, 156, 208, 260, 312, 364, 416]

/**
 * The landing page's shop (components/landing/Shop.tsx) in the app's own colours, which change at night. A copy, so
 * the app loads none of the landing page. A drawing only: the text beside it says the same.
 */
function Shop({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 36 520 304" aria-hidden="true" focusable="false" data-shop={open ? 'open' : 'broken'}>
      <g stroke={DRAWN} strokeWidth={5}>
        <rect x="62" y="96" width="396" height="244" fill={WALL} />
        <rect x="104" y="44" width="312" height="52" fill={GLOW} />
        <rect x="236" y="176" width="190" height="116" fill={open ? GLOW : 'var(--rt-glass)'} />
        <rect x="96" y="176" width="108" height="164" fill={open ? AWNING : 'var(--rt-door)'} />
      </g>
      <text x="260" y="79" textAnchor="middle" fontSize="25" fontWeight="800" fill={DRAWN}>
        Your online shop
      </text>
      <rect x="101" y="212" width="98" height="44" fill={WALL} stroke={DRAWN} strokeWidth={4} />
      <text x="150" y="242" textAnchor="middle" fontSize="23" fontWeight="800" fill={DRAWN}>
        {open ? 'Open' : 'Closed'}
      </text>
      <circle cx="190" cy="276" r="5" fill={GLOW} />
      {open ? (
        <>
          <path d="M262 244h26v24a9 9 0 0 1-9 9h-8a9 9 0 0 1-9-9z" fill={AWNING} />
          <path d="M330 212h28l9 26h-46zM344 238v36M332 276h24" fill={ALARM} stroke={DRAWN} strokeWidth={4} />
        </>
      ) : (
        <path d="M296 176l26 34-16 14 30 40" fill="none" stroke={ALARM} strokeWidth={6} />
      )}
      {AWNINGS.map((x, i) => (
        <path key={x} d={`M${x} 96h52v44a26 26 0 0 1-52 0z`} fill={i % 2 ? WALL : AWNING} stroke={DRAWN} strokeWidth={5} />
      ))}
    </svg>
  )
}

/** The shop on the ground line. `mendable` draws the open one too, over the broken one, for a verified fix only. */
export function RepairShop({ mendable }: { mendable: boolean }) {
  return (
    <div className="mend-shop" aria-hidden="true">
      <div className="mend-broken">
        <div className="mend-half mend-half-left">
          <Shop open={false} />
        </div>
        <div className="mend-half mend-half-right">
          <Shop open={false} />
        </div>
      </div>
      {mendable ? (
        <div className="mend-open">
          <Shop open />
        </div>
      ) : null}
    </div>
  )
}

const DEPTHS = ['bg-layer-1', 'bg-layer-2', 'bg-layer-3b']

/** The ground under the shop, a layer per service, with the crack through it. */
export function RepairGround({ services }: { services: readonly string[] }) {
  const shown = services.slice(-DEPTHS.length)
  return (
    <div className="mend-strip" aria-hidden="true" translate="no">
      {shown.map((service, i) => (
        <div key={service} className={DEPTHS[DEPTHS.length - shown.length + i]}>
          {service}
        </div>
      ))}
      <svg
        className="mend-crack"
        // With fewer layers, the lower part of the crack at its own size, not the whole of it squashed.
        viewBox={`0 ${252 - 84 * shown.length} 120 ${84 * shown.length}`}
        preserveAspectRatio="none"
        fill={GLOW}
        focusable="false"
      >
        <path d={END_CRACK} />
        <path d={END_STAR} transform="translate(60 210)" />
      </svg>
    </div>
  )
}
