import type { InvestigationStatus } from '@/types/api'

/** The backend's pipeline, in the order it reports it. `done` is the end of a run that completed. */
const PIPELINE = [
  { key: 'queued', label: 'Queued' },
  { key: 'collecting', label: 'Collecting' },
  { key: 'scoring', label: 'Scoring' },
  { key: 'gemini', label: 'Gemini' },
  { key: 'verifying', label: 'Verifying' },
  { key: 'done', label: 'Complete' },
] as const

export type TrackerKey = (typeof PIPELINE)[number]['key']
/** `degraded` is the end of a run that finished without Gemini's answer; `skipped` is the step it never ran. */
export type TrackerState = 'done' | 'current' | 'waiting' | 'skipped' | 'failed' | 'degraded'

export interface TrackerStep {
  key: TrackerKey
  label: string
  state: TrackerState
}

const LAST = PIPELINE.length - 1
const VERIFYING = PIPELINE.findIndex((s) => s.key === 'verifying')

/**
 * One entry per step for a status the backend reported. A step is whole: done, current or waiting,
 * never partly done. `failedAt` is the step a failed run stopped at; without it the run is only known
 * to have failed, so the end is marked and no earlier step is claimed.
 */
export function trackerSteps(status?: InvestigationStatus, failedAt?: InvestigationStatus | null): TrackerStep[] {
  const index = (key?: InvestigationStatus | null) => PIPELINE.findIndex((s) => s.key === key)
  const stateAt = (i: number): TrackerState => {
    switch (status) {
      case undefined:
        return 'waiting'
      case 'done':
        return 'done'
      case 'degraded':
        // Gemini gave no answer, so there was nothing to verify.
        return i < VERIFYING ? 'done' : i === VERIFYING ? 'skipped' : 'degraded'
      case 'failed': {
        const at = index(failedAt)
        if (at < 0 || at === LAST) return i === LAST ? 'failed' : 'waiting' // where it stopped is not known
        return i === at ? 'failed' : i < at ? 'done' : 'waiting'
      }
      default: {
        const at = index(status)
        return i < at ? 'done' : i === at ? 'current' : 'waiting'
      }
    }
  }
  return PIPELINE.map((step, i) => ({ key: step.key, label: step.label, state: stateAt(i) }))
}
