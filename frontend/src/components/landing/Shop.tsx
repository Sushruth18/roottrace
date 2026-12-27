import { INC30 } from '@/landing/inc0030'

const INK = 'var(--rt-land-drawn)'
const WALL = 'var(--rt-land-wall)'
const AWNING_BLUE = 'var(--rt-land-awning)'
const GLOW = 'var(--rt-land-glow)'
const ALARM = 'var(--rt-land-alarm)'

const AWNING = [52, 104, 156, 208, 260, 312, 364, 416]
/** Places for the alarms around the shop; one is drawn per alert in the incident. */
const ALARMS = [
  [38, 92],
  [470, 70],
  [486, 214],
  [250, 22],
]

/** The online shop, closed with its alarms going off, or open. A drawing: the text beside it says the same. */
function ShopDrawing({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 0 520 340" className="land-shop-svg" aria-hidden="true" focusable="false">
      <g stroke={INK} strokeWidth={5}>
        <rect x="62" y="96" width="396" height="244" fill={WALL} />
        <rect x="104" y="44" width="312" height="52" fill={GLOW} />
        <rect x="236" y="176" width="190" height="116" fill={open ? GLOW : 'var(--rt-land-glass)'} />
        <rect x="96" y="176" width="108" height="164" fill={open ? AWNING_BLUE : 'var(--rt-land-door)'} />
      </g>
      <text x="260" y="79" textAnchor="middle" fontSize="25" fontWeight="800" fill={INK}>
        Your online shop
      </text>
      <g className="land-sign">
        <rect x="108" y="212" width="84" height="44" fill={WALL} stroke={INK} strokeWidth={4} />
        <text x="150" y="241" textAnchor="middle" fontSize="19" fontWeight="800" fill={INK}>
          {open ? 'Open' : 'Closed'}
        </text>
      </g>
      <circle cx="190" cy="276" r="5" fill={GLOW} />
      {open ? (
        <>
          <path d="M262 244h26v24a9 9 0 0 1-9 9h-8a9 9 0 0 1-9-9z" fill={AWNING_BLUE} />
          <path d="M330 212h28l9 26h-46zM344 238v36M332 276h24" fill={ALARM} stroke={INK} strokeWidth={4} />
        </>
      ) : (
        <path d="M296 176l26 34-16 14 30 40" fill="none" stroke={ALARM} strokeWidth={6} />
      )}
      {AWNING.map((x, i) => (
        <path key={x} d={`M${x} 96h52v44a26 26 0 0 1-52 0z`} fill={i % 2 ? WALL : AWNING_BLUE} stroke={INK} strokeWidth={5} />
      ))}
      {!open &&
        ALARMS.slice(0, INC30.incident.alertCount.value).map(([x, y]) => (
          <g key={x} data-alarm="" stroke={INK}>
            <circle cx={x} cy={y} r="25" fill={ALARM} strokeWidth={5} />
            <path d={`M${x} ${y - 13}V${y + 3}M${x} ${y + 9}V${y + 13}`} strokeWidth={6} />
          </g>
        ))}
    </svg>
  )
}

/** The closed shop split in two: the same drawing twice, each half cut along the crack (landing.css). */
export function BrokenShop() {
  return (
    <>
      <div className="land-half land-half-left">
        <ShopDrawing open={false} />
      </div>
      <div className="land-half land-half-right">
        <ShopDrawing open={false} />
      </div>
    </>
  )
}

export function OpenShop() {
  return <ShopDrawing open />
}
