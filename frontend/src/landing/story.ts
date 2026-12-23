/**
 * The run's scroll story (DESIGN.md, Landing page): the drawing beside "A real run", worked out from the facts
 * file alone, so a cleaner run in that file redraws it. It uses the hero drawing's style: a flat trace that
 * spikes at each service with a 5xx alert (the logo's spike, as tall as the alert's ratio), one bracket for
 * the incident, a line from the loudest spike down to the cause, and the cause as a point below the surface.
 *
 * Coordinates are in a 600 × 348 box; labels are HTML over it, placed in percent.
 */

interface V<T> {
  readonly value: T
}

/** What the drawing reads from the facts file. `INC17` is one; another run in the same shape is another. */
export interface RunFacts {
  incident: { id: V<string> }
  alerts: readonly V<{ readonly service: string; readonly ratioPercent: number | null }>[]
  trace: { spans: V<readonly { readonly service: string }[]> }
  cause: { service: V<string> }
  change: { fromVersion: V<string>; toVersion: V<string> }
  approval: { decision: V<string> }
  verification: { stableSeconds: V<number>; outcome: V<string> }
}

/** The logo's spike: 5 wide on each side for 8.8 high. The hero drawing uses it too. */
export const SPIKE_HALF_WIDTH_PER_HEIGHT = 5 / 8.8

export const STORY_W = 600
export const STORY_H = 348
const SURFACE = 204
const TALLEST = 112
const BRACKET_Y = 38
const TICK = 12
const CAUSE_Y = SURFACE + 16
const ORIGIN_Y = 292
const ORIGIN_R = 8

/** The pinned drawing runs only here; below it, or with reduced motion, each step has a still drawing. */
export const STORY_QUERY = '(min-width: 1100px) and (prefers-reduced-motion: no-preference)'

/** A step is reached once its top passes this line, as a fraction of the viewport's height from the top. */
export const STORY_LINE = 0.5

export interface StorySpike {
  service: string
  ratio: number
  x: number
  /** In drawing units, from the surface to the apex. */
  height: number
  d: string
}

export interface StoryModel {
  surface: number
  baseline: string
  spikes: StorySpike[]
  incident: string
  bracket: { from: number; to: number; y: number; d: string }
  cause: { from: string; d: string }
  origin: { x: number; y: number; r: number; service: string; deployed: string; restored: string; approved: boolean }
  /** The label over the flat trace once the check passed, such as "Healthy for 30 s, then verified"; null if it did not. */
  recovery: string | null
}

const n1 = (n: number) => Number(n.toFixed(1))

export function storyModel(facts: RunFacts): StoryModel {
  const ratios = new Map<string, number>()
  for (const { value: a } of facts.alerts) {
    if (a.ratioPercent !== null) ratios.set(a.service, Math.max(a.ratioPercent, ratios.get(a.service) ?? 0))
  }
  const causeService = facts.cause.service.value
  // Left to right down the traced call, so the cause sits where the call ends; then any service the trace missed.
  const order = [
    ...new Set([...facts.trace.spans.value.map((s) => s.service), ...ratios.keys(), causeService]),
  ].filter((s) => ratios.has(s) || s === causeService)
  const xOf = (service: string) => n1((STORY_W * (order.indexOf(service) + 1)) / (order.length + 1))

  const loudestRatio = Math.max(...ratios.values())
  const spikes = order
    .filter((s) => ratios.has(s))
    .map((service): StorySpike => {
      const ratio = ratios.get(service)!
      const x = xOf(service)
      const height = (ratio / loudestRatio) * TALLEST
      const half = height * SPIKE_HALF_WIDTH_PER_HEIGHT
      return { service, ratio, x, height, d: `M${n1(x - half)} ${SURFACE} L${x} ${n1(SURFACE - height)} L${n1(x + half)} ${SURFACE}` }
    })

  const xs = spikes.map((s) => s.x)
  const from = Math.min(...xs)
  const to = Math.max(...xs)
  const bracket = {
    from,
    to,
    y: BRACKET_Y,
    d: `M${from} ${BRACKET_Y} H${to}` + xs.map((x) => ` M${x} ${BRACKET_Y} V${BRACKET_Y + TICK}`).join(''),
  }

  const loudest = spikes.reduce((a, b) => (b.ratio > a.ratio ? b : a))
  const causeX = xOf(causeService)
  const end = ORIGIN_Y - ORIGIN_R - 6
  const cause = {
    from: loudest.service,
    d:
      loudest.service === causeService
        ? `M${causeX} ${SURFACE + 6} V${end}`
        : `M${loudest.x} ${SURFACE + 6} V${CAUSE_Y} H${causeX} V${end}`,
  }

  return {
    surface: SURFACE,
    baseline: `M0 ${SURFACE} H${STORY_W}`,
    spikes,
    incident: facts.incident.id.value,
    bracket,
    cause,
    origin: {
      x: causeX,
      y: ORIGIN_Y,
      r: ORIGIN_R,
      service: causeService,
      deployed: facts.change.toVersion.value,
      restored: facts.change.fromVersion.value,
      approved: facts.approval.decision.value === 'approve',
    },
    recovery:
      facts.verification.outcome.value === 'verified'
        ? `Healthy for ${facts.verification.stableSeconds.value} s, then verified`
        : null,
  }
}

export interface StepParts {
  /** The spikes are up; otherwise the trace is flat. */
  spikes: boolean
  /** The bracket and its incident ID. */
  bracket: boolean
  /** The line to the cause is drawn, and the cause's point shows. */
  cause: boolean
  /** The line to the cause is visible: the fault travels. Faded, not undrawn, once it no longer does. */
  line: boolean
  /** The point is labelled with the version that went out. */
  deployed: boolean
  /** The point is labelled with the version a person approved going back to. */
  restored: boolean
  /** The trace is flat again and labelled with the recovery check. */
  recovered: boolean
}

/**
 * What the drawing shows at each step, 0 (before the first) to 5. Only the alerts are drawn, never the earlier
 * rollback: the run's intro says two rounds are joined, and the drawing makes no claim about which is which.
 */
export const STEP_PARTS: readonly StepParts[] = [
  { spikes: false, bracket: false, cause: false, line: false, deployed: false, restored: false, recovered: false },
  { spikes: true, bracket: false, cause: false, line: false, deployed: false, restored: false, recovered: false },
  { spikes: true, bracket: true, cause: false, line: false, deployed: false, restored: false, recovered: false },
  { spikes: true, bracket: true, cause: true, line: true, deployed: true, restored: false, recovered: false },
  { spikes: true, bracket: true, cause: true, line: true, deployed: false, restored: true, recovered: false },
  { spikes: false, bracket: false, cause: true, line: false, deployed: false, restored: true, recovered: true },
]
