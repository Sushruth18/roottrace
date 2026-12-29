/** "Challenge this answer" (DESIGN.md): which suspect a person picked, and which picks are possible. */
import { humanize } from '@/lib/statusStyles'
import { keepsEarlierAnswer } from '@/lib/earlierAnswer'
import type { FaultCategory, HypothesisView, Investigation, Service } from '@/types/api'
import { FAULT_CATEGORIES, SERVICES } from '@/types/domain'

export interface ChallengePick {
  service: Service
  category: FaultCategory
}

type AiAnswer = Pick<HypothesisView, 'suspected_service' | 'fault_category'> | null

/** `unknown` names no cause, so there is nothing to look for. */
export const CHALLENGE_CATEGORIES = FAULT_CATEGORIES.filter((category) => category !== 'unknown')

/** The service says nothing when no service has a fault. */
export const serviceMatters = (category: FaultCategory | '') => category !== 'no_clear_fault'

/** Whether this pair is what the AI already said. */
export function isAiAnswer(answer: AiAnswer, service: Service | '', category: FaultCategory | ''): boolean {
  if (!answer || category !== answer.fault_category) return false
  return !serviceMatters(category) || service === answer.suspected_service
}

/** The pick to ask about, or null while it is not complete or is the AI's own answer. */
export function completePick(
  answer: AiAnswer,
  service: Service | '',
  category: FaultCategory | '',
): ChallengePick | null {
  if (!category || isAiAnswer(answer, service, category)) return null
  // The API wants a service either way; always the same one, so it is one question.
  if (!serviceMatters(category)) return { service: SERVICES[0], category }
  return service ? { service, category } : null
}

/** "payment, deployment regression", or only the cause where the service says nothing. */
export function suspectParts(suspect: { service: string; category: string }) {
  const matters = suspect.category !== 'no_clear_fault'
  return { service: matters ? suspect.service : null, category: humanize(suspect.category) }
}

/** A finished run with an answer or with evidence to check a suspect against. */
export function canChallenge(investigation: Investigation): boolean {
  const finished = ['done', 'degraded', 'failed'].includes(investigation.status)
  return finished && (investigation.hypotheses.length > 0 || investigation.evidence_ids.length > 0)
}

/**
 * What can be challenged: the answer on the page, which is the earlier run's after a run without one.
 * `busy`: a run is in progress, so the latest one cannot be challenged yet.
 */
export function challengeTarget(investigation: Investigation | null, earlier: Investigation | null, busy: boolean) {
  const earlierShown =
    !busy && investigation && keepsEarlierAnswer(investigation) && earlier && earlier.id !== investigation.id &&
    earlier.hypotheses.length > 0
      ? earlier
      : null
  const run = earlierShown ?? investigation
  return {
    earlierShown,
    challenged: earlierShown ?? (!busy && investigation && canChallenge(investigation) ? investigation : null),
    answer: [...(run?.hypotheses ?? [])].sort((a, b) => a.rank - b.rank)[0] ?? null,
  }
}

export interface ChallengeForm {
  service: Service | ''
  category: FaultCategory | ''
}

/** The form as one text, so the page's drafts keep it while another tab is open. */
export const writeForm = (form: ChallengeForm) => JSON.stringify(form)

export function readForm(text: string): ChallengeForm {
  return text ? (JSON.parse(text) as ChallengeForm) : { service: '', category: '' }
}
