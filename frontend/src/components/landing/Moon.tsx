const STARS = [
  [20, 40, 2.5],
  [84, 96, 2],
  [130, 22, 2],
  [178, 74, 2.5],
  [306, 30, 2],
  [352, 92, 2.5],
  [402, 50, 2],
]

/** The moon and stars over the hero at night, from the approved design. landing.css hides them in light. */
export function Moon() {
  return (
    <svg viewBox="0 0 420 130" className="land-moon" aria-hidden="true" focusable="false">
      <path d="M236 24a30 30 0 1 0 22 50 25 25 0 0 1-22-50z" fill="var(--rt-land-moon)" />
      {STARS.map(([x, y, r]) => (
        <circle key={x} cx={x} cy={y} r={r} fill="var(--rt-land-star)" />
      ))}
    </svg>
  )
}
