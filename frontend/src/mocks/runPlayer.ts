/**
 * A scripted investigation run for the mock server, shaped like the real backend.
 *
 * It sends what the SSE stream sends: `investigation.step` (step = status; collecting, scoring,
 * gemini, verifying, then done, degraded or failed; degraded skips verifying), and
 * `hypothesis.updated` just before `done`. The `detail` objects are the ones the investigator
 * reports: collecting {source}, gemini {evidence}, done {hypotheses}, degraded {degraded_reason},
 * failed {reason}. A fetch of the investigation sees the same status at the same moment.
 *
 * Pick one with `?mock=` in the page URL (add `&speed=4` to play it faster):
 *   run           a full run at a realistic pace, ending in an answer
 *   run-failed    stops at scoring, failed
 *   run-degraded  Gemini gives no answer, degraded
 *   run-lost      the event stream drops during Gemini; the page polls and still finds the end
 *   rerun-failed  the page opens on the finished answer; Re-run investigation then fails at scoring
 */
import type { InvestigationStatus } from '@/types/api'

export type RunScenario = 'run' | 'run-failed' | 'run-degraded' | 'run-lost' | 'rerun-failed'
const SCENARIOS: readonly string[] = ['run', 'run-failed', 'run-degraded', 'run-lost', 'rerun-failed']

export type MockRunMessage =
  | { kind: 'step'; data: string }
  | { kind: 'hypothesis'; data: string }
  | { kind: 'connection'; state: 'live' | 'reconnecting' }

export interface MockRunState {
  incidentId: string
  scenario: RunScenario
  status: InvestigationStatus
  startedAt: string | null
  finishedAt: string | null
  reason: string | null
  evidenceCount: number | null
  /** Where the run reads telemetry, as the collecting step says: the investigation's mode (live or bundle). */
  telemetry: string
}

interface Beat {
  /** Milliseconds after the previous beat, at speed 1. */
  wait: number
  step: Exclude<InvestigationStatus, 'queued'>
  detail?: (state: MockRunState) => Record<string, unknown> | null
  reason?: string
}

// Roughly what a real run takes: Gemini is most of it.
const HEAD: Beat[] = [
  { wait: 1200, step: 'collecting', detail: (s) => ({ source: s.telemetry }) },
  { wait: 6000, step: 'scoring' },
  { wait: 3000, step: 'gemini', detail: (s) => ({ evidence: s.evidenceCount }) },
]
const TAIL: Record<Exclude<RunScenario, 'run-failed' | 'rerun-failed'>, Beat[]> = {
  run: [
    { wait: 22_000, step: 'verifying' },
    { wait: 2500, step: 'done', detail: () => ({ hypotheses: 2, hallucinated_dropped: 0 }) },
  ],
  'run-lost': [
    { wait: 22_000, step: 'verifying' },
    { wait: 2500, step: 'done', detail: () => ({ hypotheses: 2, hallucinated_dropped: 0 }) },
  ],
  'run-degraded': [
    {
      wait: 24_000,
      step: 'degraded',
      reason: 'gemini timeout after 3 attempts',
      detail: () => ({ degraded_reason: 'gemini timeout after 3 attempts' }),
    },
  ],
}
const FAILED_AT_SCORING: Beat = {
  wait: 5000,
  step: 'failed',
  reason: 'loki query timed out after 3 attempts',
  detail: () => ({ reason: 'loki query timed out after 3 attempts' }),
}

/** In `run-lost` the stream drops this long after Gemini starts. */
const DROP_AFTER_GEMINI_MS = 2000

type Listener = (message: MockRunMessage) => void
const listeners = new Set<Listener>()
const runs = new Map<string, MockRunState>()
const timers = new Set<ReturnType<typeof setTimeout>>()
let connection: 'live' | 'reconnecting' | null = null
let counter = 0
let firstRunStarted = false

export function mockRunScenario(): RunScenario | null {
  if (typeof window === 'undefined') return null
  const value = new URLSearchParams(window.location.search).get('mock')
  return value !== null && SCENARIOS.includes(value) ? (value as RunScenario) : null
}

function speed(): number {
  if (typeof window === 'undefined') return 1
  const value = Number(new URLSearchParams(window.location.search).get('speed'))
  return Number.isFinite(value) && value > 0 ? value : 1
}

function emit(message: MockRunMessage) {
  listeners.forEach((listener) => listener(message))
}

function envelope(incidentId: string, event: string, data: Record<string, unknown>): string {
  counter += 1
  return JSON.stringify({
    id: `mock-${counter}`,
    incident_id: incidentId,
    event,
    data,
    at: new Date().toISOString(),
  })
}

export function subscribeMockRun(listener: Listener): () => void {
  listeners.add(listener)
  if (connection) listener({ kind: 'connection', state: connection })
  return () => {
    listeners.delete(listener)
  }
}

export function mockRunState(investigationId: string): MockRunState | null {
  return runs.get(investigationId) ?? null
}

/** True until the run has ended, whatever it ends in. */
export function mockRunIsActive(state: MockRunState): boolean {
  return state.status !== 'done' && state.status !== 'degraded' && state.status !== 'failed'
}

/** Called at each step of a run, with the run's state at that moment, before the stream says so. */
export type MockRunStepHook = (step: Exclude<InvestigationStatus, 'queued'>, state: MockRunState) => void

/** Whether the page's first read plays the first investigation (rerun-failed plays only a re-run). */
export function firstMockRunPlays(): boolean {
  const scenario = mockRunScenario()
  return scenario !== null && scenario !== 'rerun-failed'
}

/** Starts the run of the first investigation, once, when the page first asks for the incident. */
export function ensureFirstMockRun(
  incidentId: string,
  investigationId: string,
  evidenceCount: number,
  onStep?: MockRunStepHook,
  telemetry = 'live',
) {
  if (firstRunStarted || !firstMockRunPlays()) return
  firstRunStarted = true
  startMockRun(incidentId, investigationId, evidenceCount, onStep, telemetry)
}

export function startMockRun(
  incidentId: string,
  investigationId: string,
  evidenceCount: number,
  onStep?: MockRunStepHook,
  telemetry = 'live',
) {
  const scenario = mockRunScenario()
  if (scenario === null) return
  const state: MockRunState = {
    incidentId,
    scenario,
    status: 'queued',
    startedAt: null,
    finishedAt: null,
    reason: null,
    evidenceCount: null,
    telemetry,
  }
  runs.set(investigationId, state)
  connection = 'live'
  emit({ kind: 'connection', state: 'live' })

  const beats =
    scenario === 'run-failed' || scenario === 'rerun-failed'
      ? [HEAD[0], HEAD[1], FAILED_AT_SCORING]
      : [...HEAD, ...TAIL[scenario]]
  const scale = speed()
  let at = 0
  let silent = false
  beats.forEach((beat) => {
    at += beat.wait / scale
    schedule(at, () => {
      const now = new Date().toISOString()
      state.status = beat.step
      state.startedAt ??= now
      if (beat.step === 'gemini') state.evidenceCount = evidenceCount
      if (beat.step === 'done' || beat.step === 'degraded' || beat.step === 'failed') {
        state.finishedAt = now
        state.reason = beat.reason ?? null
      }
      onStep?.(beat.step, state)
      if (silent) return
      if (beat.step === 'done') {
        for (const rank of [1, 2]) {
          emit({
            kind: 'hypothesis',
            data: envelope(incidentId, 'hypothesis.updated', {
              investigation_id: investigationId,
              hypothesis_id: `${investigationId}-h${rank}`,
              rank,
              status: 'evidence_verified',
            }),
          })
        }
      }
      emit({
        kind: 'step',
        data: envelope(incidentId, 'investigation.step', {
          investigation_id: investigationId,
          step: beat.step,
          status: beat.step,
          detail: beat.detail?.(state) ?? null,
        }),
      })
    })
    if (scenario === 'run-lost' && beat.step === 'gemini') {
      schedule(at + DROP_AFTER_GEMINI_MS / scale, () => {
        silent = true
        connection = 'reconnecting'
        emit({ kind: 'connection', state: 'reconnecting' })
      })
    }
  })
}

function schedule(ms: number, fn: () => void) {
  const id = setTimeout(() => {
    timers.delete(id)
    fn()
  }, ms)
  timers.add(id)
}

/** For tests: forget every run and stop its timers. */
export function resetMockRuns() {
  timers.forEach(clearTimeout)
  timers.clear()
  runs.clear()
  listeners.clear()
  connection = null
  counter = 0
  firstRunStarted = false
}
