import { Building } from '@/components/street/Building'
import { GROUND_CRACK, GROUND_STAR } from '@/components/street/groundCrack'
import { groundText, type Ground } from '@/lib/ground'
import { cn } from '@/lib/utils'

/** Deeper is darker. The origin always has the deepest. */
const DEPTHS = [
  'bg-layer-1',
  'bg-layer-2',
  'bg-[color-mix(in_oklab,var(--rt-layer-2),var(--rt-layer-3b))]',
  'bg-layer-3b',
]

/**
 * One layer per service, from the shop front down, and the crack that runs to the likely origin. Without an origin
 * the crack has no star and goes on out of the picture. `suffix` ends its text alternative.
 */
export function GroundPicture({ ground, healed, suffix = '' }: { ground: Ground; healed: boolean; suffix?: string }) {
  const { layers, more, origin } = ground
  const rest =
    more.length > 0 ? (
      <div key="more" data-more="" className="ground-more bg-layer-3b">
        and {more.length} more
      </div>
    ) : null
  return (
    <div
      role="img"
      aria-label={`${groundText(ground, healed)}${suffix}`}
      translate="no"
      data-healed={healed || undefined}
      data-star={origin ? '' : undefined}
      className="ground"
    >
      {layers.map((layer, i) => [
        layer.origin ? rest : null,
        <div
          key={layer.service}
          data-layer={layer.service}
          data-origin={layer.origin || undefined}
          className={cn('ground-layer', DEPTHS[layer.origin ? DEPTHS.length - 1 : i])}
        >
          <b className="wrap-anywhere">{layer.service}</b>
          <span>{layer.label}</span>
        </div>,
      ])}
      {origin ? null : rest}
      <div className="ground-column">
        <div className="ground-break">
          <svg viewBox="0 0 130 330" preserveAspectRatio="none" fill="var(--rt-glow)" focusable="false" className="ground-crack">
            <path d={GROUND_CRACK} />
          </svg>
          {origin ? (
            <svg data-ground-star="" viewBox="-74 -74 148 148" fill="var(--rt-glow)" focusable="false" className="ground-star">
              <path d={GROUND_STAR} />
            </svg>
          ) : null}
        </div>
        {origin ? (
          <div className="ground-origin">
            <Building service={origin} state="still" />
          </div>
        ) : null}
      </div>
    </div>
  )
}
