/**
 * The state of the investigation being watched, built only from what the backend reports.
 *
 * The backend sends `investigation.step` with step = status, in this order and never backwards:
 * collecting, scoring, gemini, verifying, then one of done, degraded or failed (degraded skips
 * verifying). A reconnect sends a snapshot of the latest step first. Nothing here estimates a
 * percentage, a step the backend did not name, or a time remaining.
 */

export const RUN_STEPS = ['collecting', 'scoring', 'gemini', 'verifying'] as const
export type RunStep = (typeof RUN_STEPS)[number]
export type RunOutcome = 'done' | 'degraded' | 'failed'
type Current = RunStep | 'queued'

const ORDER: Record<string, number> = {
  queued: 0,
  collecting: 1,
  scoring: 2,
  gemini: 3,
  verifying: 4,
}
const OUTCOMES: readonly string[] = ['done', 'degraded', 'failed']
/** The step ends the run. */
export const isRunOutcome = (step: string) => OUTCOMES.includes(step)

export const STEP_LABELS: Record<RunStep, string> = {
  collecting: 'Collecting telemetry',
  scoring: 'Scoring candidates',
  gemini: 'Asking Gemini',
  verifying: 'Verifying citations',
}

/** No step for this long and the tile says it is still waiting. Gemini can take tens of seconds. */
export const STALL_AFTER_MS = 15_000

export interface StepEvent {
  investigationId: string
  step: string
  /** The server's time for the step, ISO. */
  at: string | null
  detail: Record<string, unknown> | null
  /** Browser clock when the event arrived; used only to say how long nothing has changed. */
  receivedAt: number
  /** `poll` when the status came from a fetch, not the event stream. */
  source: 'stream' | 'poll'
  /** When the run began, if the sender knows it (a fetched investigation does). */
  startedAt?: string | null
}

export interface RunState {
  investigationId: string | null
  current: Current | null
  outcome: RunOutcome | null
  reason: string | null
  /** Server time (ms) of the first step seen for this run. */
  startedAt: number | null
  endedAt: number | null
  /** Browser clock (ms) of the last change of step or outcome. */
  lastChangeAt: number | null
  /** From the gemini step's detail: how many evidence items went to the model. */
  evidenceCount: number | null
  /** From the collecting step's detail: `live` or `bundle` (a replay). */
  telemetry: string | null
  /** True once any event came from a fetch rather than the stream. */
  polled: boolean
}

export const EMPTY_RUN: RunState = {
  investigationId: null,
  current: null,
  outcome: null,
  reason: null,
  startedAt: null,
  endedAt: null,
  lastChangeAt: null,
  evidenceCount: null,
  telemetry: null,
  polled: false,
}

function toMs(iso: string | null): number | null {
  if (!iso) return null
  const ms = Date.parse(iso)
  return Number.isNaN(ms) ? null : ms
}

function textOf(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : null
}

export function reduceRun(state: RunState, event: StepEvent): RunState {
  const known = event.step in ORDER || OUTCOMES.includes(event.step)
  if (!known || !event.investigationId) return state

  const at = toMs(event.at)
  let base = state
  if (state.investigationId !== null && state.investigationId !== event.investigationId) {
    // Another run. Only one that began after this one replaces it; an older one is a late event.
    if (at !== null && state.startedAt !== null && at < state.startedAt) return state
    base = EMPTY_RUN
  }

  if (base.outcome !== null) return base // an outcome is final
  const isOutcome = OUTCOMES.includes(event.step)
  if (!isOutcome && base.current !== null && ORDER[event.step] <= ORDER[base.current]) {
    return base // a duplicate or a late event
  }

  const detail = event.detail
  const next: RunState = {
    ...base,
    investigationId: event.investigationId,
    startedAt: base.startedAt ?? toMs(event.startedAt ?? null) ?? at ?? event.receivedAt,
    lastChangeAt: event.receivedAt,
    polled: base.polled || event.source === 'poll',
  }
  if (isOutcome) {
    next.outcome = event.step as RunOutcome
    next.endedAt = at ?? event.receivedAt
    next.reason =
      event.step === 'done'
        ? null
        : textOf(detail?.reason) ?? textOf(detail?.degraded_reason) ?? textOf(detail?.error)
    return next
  }
  next.current = event.step as Current
  if (event.step === 'gemini' && typeof detail?.evidence === 'number') {
    next.evidenceCount = detail.evidence
  }
  if (event.step === 'collecting') next.telemetry = textOf(detail?.source)
  return next
}

export function runIsActive(state: RunState): boolean {
  return state.investigationId !== null && state.outcome === null
}

export type StepRowState = 'done' | 'current' | 'waiting' | 'skipped' | 'failed'
export interface StepRow {
  step: RunStep
  label: string
  state: StepRowState
}

/** One row per backend step: done, current, waiting, or (after an early outcome) not reached. */
export function stepRows(state: RunState): StepRow[] {
  const at = state.current && state.current !== 'queued' ? ORDER[state.current] : 0
  return RUN_STEPS.map((step) => {
    const index = ORDER[step]
    let rowState: StepRowState
    if (state.outcome === 'done') rowState = 'done'
    else if (state.outcome === 'degraded') rowState = index <= at ? 'done' : 'skipped'
    else if (state.outcome === 'failed') {
      rowState = index < at ? 'done' : index === at ? 'failed' : 'skipped'
    } else rowState = index < at ? 'done' : index === at ? 'current' : 'waiting'
    return { step, label: STEP_LABELS[step], state: rowState }
  })
}

/** Time since the run's first reported step, frozen at the outcome. Null until a step is known. */
export function elapsedMs(state: RunState, now: number): number | null {
  if (state.startedAt === null) return null
  const end = state.outcome !== null && state.endedAt !== null ? state.endedAt : now
  return Math.max(0, end - state.startedAt)
}

/** "0:07", "1:34": whole seconds. */
export function formatElapsed(ms: number): string {
  const total = Math.floor(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** Whole seconds since the step last changed, once that passes the threshold; else null. */
export function waitingSeconds(
  state: RunState,
  now: number,
  thresholdMs: number = STALL_AFTER_MS,
): number | null {
  if (!runIsActive(state) || state.lastChangeAt === null) return null
  const quiet = now - state.lastChangeAt
  return quiet >= thresholdMs ? Math.floor(quiet / 1000) : null
}

/** An `investigation.step` SSE message, or null when it is not one. */
export function parseStepEnvelope(raw: string, receivedAt: number): StepEvent | null {
  try {
    const envelope = JSON.parse(raw) as {
      at?: unknown
      data?: {
        investigation_id?: unknown
        step?: unknown
        status?: unknown
        detail?: unknown
      } | null
    }
    const data = envelope?.data
    const step = typeof data?.step === 'string' ? data.step : data?.status
    if (typeof data?.investigation_id !== 'string' || typeof step !== 'string') return null
    return {
      investigationId: data.investigation_id,
      step,
      at: typeof envelope.at === 'string' ? envelope.at : null,
      detail:
        data.detail && typeof data.detail === 'object' ? (data.detail as Record<string, unknown>) : null,
      receivedAt,
      source: 'stream',
    }
  } catch {
    return null
  }
}

/** What a fetched investigation says about the run, as a step event, for when the stream is behind or lost. */
export function observeInvestigation(
  inv: {
    id: string
    status: string
    started_at: string | null
    finished_at: string | null
    degraded_reason?: string | null
    error?: string | null
  },
  receivedAt: number,
): StepEvent {
  const reason = inv.status === 'failed' ? inv.error : inv.degraded_reason
  return {
    investigationId: inv.id,
    step: inv.status,
    at: (OUTCOMES.includes(inv.status) ? inv.finished_at : null) ?? inv.started_at ?? new Date(receivedAt).toISOString(),
    detail: reason ? { reason } : null,
    receivedAt,
    source: 'poll',
    startedAt: inv.started_at,
  }
}
