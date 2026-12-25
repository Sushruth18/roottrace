import type { ReactNode } from 'react'

import type { Service } from '@/types/api'

const DRAWN = 'var(--rt-drawn)'
const WALL = 'var(--rt-wall)'
const GLASS = 'var(--rt-glass)'
const AWNING = 'var(--rt-awning)'
const DOOR = 'var(--rt-door)'
const GLOW = 'var(--rt-glow)'
const ALARM = 'var(--rt-alarm)'

interface Drawing {
  shape: ReactNode
  /** The sign: its left edge, top and width. */
  sign: [x: number, y: number, width: number]
}

/** One drawing per service, from docs/design/app-street/inbox.html. Change them there first. */
const DRAWINGS: Record<Service, Drawing> = {
  gateway: {
    sign: [12, 58, 126],
    shape: (
      <>
        <rect x="20" y="58" width="110" height="142" fill={WALL} />
        <path d="M42 200V138a33 33 0 0 1 66 0V200z" fill={DOOR} />
        <path d="M75 105V200" />
      </>
    ),
  },
  order: {
    sign: [12, 58, 126],
    shape: (
      <>
        <rect x="16" y="74" width="118" height="126" fill={WALL} />
        <rect x="34" y="138" width="82" height="44" fill={GLASS} />
        {[10, 36, 62, 88, 114].map((x, i) => (
          <path key={x} d={`M${x} 92h26v18a13 13 0 0 1-26 0z`} fill={i % 2 ? WALL : AWNING} />
        ))}
      </>
    ),
  },
  payment: {
    sign: [12, 58, 126],
    shape: (
      <>
        <path d="M8 60L75 14 142 60z" fill={AWNING} />
        <rect x="18" y="60" width="114" height="140" fill={WALL} />
        <path d="M36 104V188M62 104V188M88 104V188M114 104V188" />
        <path d="M12 190H138V200H12z" fill={WALL} />
      </>
    ),
  },
  inventory: {
    sign: [8, 58, 134],
    shape: (
      <>
        <path d="M6 60L30 30H120L144 60z" fill={DOOR} />
        <rect x="12" y="60" width="126" height="140" fill={WALL} />
        <rect x="36" y="118" width="78" height="82" fill={GLASS} />
        <path d="M36 134H114M36 150H114M36 166H114" />
      </>
    ),
  },
  catalog: {
    sign: [12, 58, 126],
    shape: (
      <>
        <rect x="24" y="26" width="102" height="174" fill={WALL} />
        <rect x="38" y="106" width="74" height="34" fill={GLASS} />
        <path d="M50 110V136M62 110V136M74 114V136M86 110V136M98 112V136" />
        <rect x="58" y="154" width="34" height="46" fill={AWNING} />
      </>
    ),
  },
  auth: {
    sign: [28, 58, 94],
    shape: (
      <>
        <rect x="38" y="10" width="74" height="190" fill={WALL} />
        <path d="M34 10H116V-6H100V2H86V-6H64V2H50V-6H34z" fill={AWNING} />
        <circle cx="75" cy="124" r="13" fill={DRAWN} stroke="none" />
        <path d="M75 126l10 34H65z" fill={DRAWN} stroke="none" />
      </>
    ),
  },
  postgres: {
    sign: [10, 66, 130],
    shape: (
      <>
        <path d="M22 40V200H128V40z" fill={WALL} />
        <path d="M22 120c0 22 106 22 106 0M22 160c0 22 106 22 106 0" fill="none" />
        <ellipse cx="75" cy="40" rx="53" ry="17" fill={AWNING} />
      </>
    ),
  },
}

/** What a building shows. `unknown`: it stands straight, and nothing is claimed about it. */
export type BuildingState = 'shaking' | 'still' | 'unknown'

const STATE_WORDS: Record<BuildingState, string> = {
  shaking: 'shaking',
  still: 'standing still',
  unknown: 'not known',
}

/** A service, drawn. Its name for a screen reader says what the drawing shows: "gateway, shaking". */
export function Building({ service, state }: { service: Service; state: BuildingState }) {
  const { shape, sign } = DRAWINGS[service]
  const [x, y, width] = sign
  return (
    <svg
      viewBox="0 -10 150 210"
      role="img"
      aria-label={`${service}, ${STATE_WORDS[state]}`}
      focusable="false"
      className="block h-auto w-full overflow-visible"
      stroke={DRAWN}
      strokeWidth={5}
    >
      {shape}
      <rect x={x} y={y} width={width} height="34" fill={GLOW} />
      <text
        x="75"
        y={y + 24}
        textAnchor="middle"
        fontSize="21"
        fontWeight="800"
        fill={DRAWN}
        stroke="none"
        className="street-sign-name"
      >
        {service}
      </text>
      {state === 'shaking' ? (
        <g data-alarm="">
          <circle cx="132" cy="22" r="19" fill={ALARM} />
          <path d="M132 12V25M132 29V33" />
        </g>
      ) : null}
    </svg>
  )
}
