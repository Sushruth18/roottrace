import { useId, useMemo, type CSSProperties } from 'react'

import { INC17 } from '@/landing/inc0017'
import { STEP_PARTS, STORY_H, STORY_W, storyModel, type RunFacts } from '@/landing/story'

/**
 * The drawing beside "A real run" at one step, 0 to 5, in the hero drawing's style. Every label, height and
 * version comes from the facts (src/landing/inc0017.ts by default). It is an extra: hidden from screen
 * readers, since each step's text says everything it shows.
 *
 * `live` is the pinned drawing: its parts move between steps (index.css, "The run's scroll story"), unless
 * `instant`, for a jump. A drawing that is not live is a still of its step.
 */

const pct = (n: number) => `${(n / STORY_W) * 100}%`
const pctY = (n: number) => `${(n / STORY_H) * 100}%`
const on = (shown: boolean) => (shown ? 'true' : 'false')

/** Delays that put a step's changes in order: `in` when a part appears, `out` when it goes. */
const delay = (inMs: number, outMs = 0) => ({ '--in': `${inMs}ms`, '--out': `${outMs}ms` }) as CSSProperties

const LABEL = 'absolute text-[13px] leading-none whitespace-nowrap text-foreground sm:text-[15px]'

/** How far above the flat trace the recovery label sits, clear of the service names on it. */
const RECOVERY_LIFT = 58

export function StoryDrawing({
  step,
  facts = INC17,
  live = false,
  instant = false,
}: {
  step: number
  facts?: RunFacts
  live?: boolean
  instant?: boolean
}) {
  const model = useMemo(() => storyModel(facts), [facts])
  const parts = STEP_PARTS[step]
  const id = useId().replace(/[^\w-]/g, '')
  const { origin } = model
  const approved = parts.restored && origin.approved

  return (
    <div
      aria-hidden="true"
      data-story-drawing=""
      data-story-step={step}
      data-story-live={live ? '' : undefined}
      data-instant={live && instant ? '' : undefined}
      className="rt-story relative w-full [container-type:inline-size]"
      style={{ aspectRatio: `${STORY_W} / ${STORY_H}` }}
    >
      <svg
        viewBox={`0 0 ${STORY_W} ${STORY_H}`}
        focusable="false"
        className="absolute inset-0 size-full overflow-visible text-foreground"
      >
        <defs>
          {/* Lines draw themselves through these masks, so the visible line keeps its dashes and width. */}
          <mask id={`${id}-bracket`} maskUnits="userSpaceOnUse" x={0} y={0} width={STORY_W} height={STORY_H}>
            <path
              d={model.bracket.d}
              data-on={on(parts.bracket)}
              className="rt-story-draw"
              style={delay(0, 120)}
              pathLength={1}
              fill="none"
              stroke="white"
              strokeWidth={16}
            />
          </mask>
          <mask id={`${id}-cause`} maskUnits="userSpaceOnUse" x={0} y={0} width={STORY_W} height={STORY_H}>
            <path
              d={model.cause.d}
              data-on={on(parts.cause)}
              className="rt-story-draw"
              style={delay(0, 160)}
              pathLength={1}
              fill="none"
              stroke="white"
              strokeWidth={16}
            />
          </mask>
        </defs>

        <path d={model.baseline} fill="none" stroke="currentColor" strokeWidth={3} vectorEffect="non-scaling-stroke" />
        {model.spikes.map((s) => (
          <g
            key={s.service}
            data-part={`spike-${s.service}`}
            data-on={on(parts.spikes)}
            className="rt-story-spike"
            style={{ transformOrigin: `${s.x}px ${model.surface}px` }}
          >
            <path
              d={s.d}
              fill="none"
              stroke="currentColor"
              strokeWidth={3}
              strokeMiterlimit={6}
              strokeLinecap="butt"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        ))}

        <g data-part="bracket" data-on={on(parts.bracket)} mask={`url(#${id}-bracket)`}>
          <path
            d={model.bracket.d}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.5}
            vectorEffect="non-scaling-stroke"
          />
        </g>

        {/* Drawn from step 3; faded, not undrawn, at step 5 when the fault no longer travels. */}
        <g
          data-part="cause"
          data-on={on(parts.line)}
          data-faded={on(parts.cause && !parts.line)}
          className="rt-story-dim"
          mask={`url(#${id}-cause)`}
        >
          <path
            d={model.cause.d}
            fill="none"
            stroke="var(--rt-link)"
            strokeWidth={2}
            strokeDasharray="5 5"
            vectorEffect="non-scaling-stroke"
          />
        </g>

        <g
          data-part="origin"
          data-on={on(parts.cause)}
          className="rt-story-pop"
          style={{ ...delay(420), transformOrigin: `${origin.x}px ${origin.y}px` }}
        >
          <circle cx={origin.x} cy={origin.y} r={origin.r} fill="var(--rt-link)" />
        </g>
        {/* A person's mark: the solid ink ring of a human-confirmed answer (never green). */}
        <g
          data-part="approved"
          data-on={on(approved)}
          className="rt-story-pop"
          style={{ ...delay(180), transformOrigin: `${origin.x}px ${origin.y}px` }}
        >
          <circle
            cx={origin.x}
            cy={origin.y}
            r={origin.r + 6}
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            vectorEffect="non-scaling-stroke"
          />
        </g>
      </svg>

      <div>
        {model.spikes.map((s) => (
          <span
            key={s.service}
            data-label=""
            data-on="true"
            data-spike-label={s.service}
            data-up={on(parts.spikes)}
            className={`rt-story-rise ${LABEL} -translate-x-1/2 -translate-y-full pb-2 font-bold`}
            style={{ left: pct(s.x), top: pctY(model.surface - s.height), '--drop': `${(s.height / STORY_W) * 100}cqw` } as CSSProperties}
          >
            {s.service}
          </span>
        ))}
        <span
          data-label=""
          data-on={on(parts.bracket)}
          className={`rt-story-fade ${LABEL} -translate-x-1/2 -translate-y-full pb-2 font-mono font-medium`}
          style={{ ...delay(280), left: pct((model.bracket.from + model.bracket.to) / 2), top: pctY(model.bracket.y) }}
        >
          {model.incident}
        </span>
        {model.recovery ? (
          <span
            data-label=""
            data-on={on(parts.recovered)}
            className={`rt-story-fade ${LABEL} -translate-x-1/2 -translate-y-full text-muted-foreground`}
            style={{ ...delay(520), left: pct(STORY_W / 2), top: pctY(model.surface - RECOVERY_LIFT) }}
          >
            {model.recovery}
          </span>
        ) : null}
        <span
          className={`${LABEL} flex -translate-x-full -translate-y-1/2 gap-[1ch] pr-4 font-mono font-medium`}
          style={{ left: pct(origin.x), top: pctY(origin.y) }}
        >
          <span data-label="" data-on={on(parts.cause)} className="rt-story-fade" style={delay(480)}>
            {origin.service}
          </span>
          <span className="grid">
            <span
              data-label=""
              data-on={on(parts.deployed)}
              className="rt-story-fade [grid-area:1/1]"
              style={delay(480)}
            >
              {origin.deployed}
            </span>
            <span data-label="" data-on={on(parts.restored)} className="rt-story-fade [grid-area:1/1]" style={delay(160)}>
              {origin.restored}
            </span>
          </span>
        </span>
        <span
          data-label=""
          data-on={on(approved)}
          className={`rt-story-fade ${LABEL} -translate-x-full pt-1 pr-4 text-muted-foreground`}
          style={{ ...delay(260), left: pct(origin.x), top: pctY(origin.y + origin.r + 4) }}
        >
          approved by a person
        </span>
      </div>
    </div>
  )
}
