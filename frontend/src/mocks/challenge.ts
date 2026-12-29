/**
 * GET /investigations/{id}/challenge in mock mode. The results are the backend rules' own, worked out from the
 * mock evidence by scripts/gen-challenge-mock.mjs; nothing here decides what a sign says.
 */
import { ApiError } from '@/lib/apiError'
import { hasCodeSample } from '@/mocks/codefix'
import generated from '@/mocks/challenge.gen.json'
import { mockGetInvestigation } from '@/mocks/store'
import type { Challenge, ChallengeAnswer, ChallengeSuspect, FaultCategory, SecondOpinion, Service } from '@/types/api'
import { SERVICES } from '@/types/domain'

interface ResultSet {
  answer: ChallengeAnswer
  challengers: Record<string, ChallengeSuspect>
  /** The comparing sentence next to the answer, and without one. */
  compared: Record<string, Challenge['comparison']>
  alone: Record<string, Challenge['comparison']>
}

const RESULTS = generated as unknown as Record<'stored' | 'bare', ResultSet>

export async function mockGetChallenge(
  investigationId: string,
  service: Service,
  category: FaultCategory,
): Promise<Challenge> {
  if (hasCodeSample(investigationId)) {
    throw new ApiError(422, 'This sample has no checklist comparison.', 'invalid_suspect')
  }
  const investigation = await mockGetInvestigation(investigationId)
  const lead = investigation.hypotheses.find((h) => h.rank === 1) ?? null
  const results = RESULTS[investigation.evidence_ids.length > 0 ? 'stored' : 'bare']
  const key = `${service}/${category}`
  const challenger = results.challengers[key]
  const comparison = (lead ? results.compared : results.alone)[key]
  if (!challenger || !comparison) {
    throw new ApiError(422, `${service}, ${category} cannot be compared with the answer`, 'invalid_suspect')
  }
  return {
    investigation_id: investigationId,
    answer: lead
      ? {
          ...results.answer,
          hypothesis_id: lead.id,
          service: lead.suspected_service,
          category: lead.fault_category,
          status: lead.status,
        }
      : null,
    challenger,
    comparison,
  }
}

/** The second opinion in mock mode: the generated results above, counted as the backend counts them. */
export async function mockGetSecondOpinion(investigationId: string): Promise<SecondOpinion> {
  // The generated checklist belongs to the original mock investigation only.
  if (hasCodeSample(investigationId)) {
    return { investigation_id: investigationId, status: 'cannot_compare', compared: 0, equal: 0, rivals: [] }
  }
  const investigation = await mockGetInvestigation(investigationId)
  const lead = investigation.hypotheses.find((h) => h.rank === 1) ?? null
  const results = RESULTS[investigation.evidence_ids.length > 0 ? 'stored' : 'bare']
  const comparisons = lead ? results.compared : results.alone
  const score = (s: ChallengeSuspect) => s.found - s.speaks_against
  // "No clear fault" once: the service makes no difference.
  const all = Object.entries(results.challengers).filter(
    ([key, s]) =>
      s.category !== 'unknown' &&
      (s.category !== 'no_clear_fault' || key.startsWith(`${SERVICES[0]}/`)) &&
      s.no_data < s.signs.length,
  )
  const compared = lead
    ? all.filter(
        ([key, s]) =>
          comparisons[key]?.outcome !== 'cannot_compare' &&
          !(s.category === lead.fault_category && (s.service === lead.suspected_service || s.category === 'no_clear_fault')),
      )
    : all
  const best = Math.max(0, ...compared.map(([, s]) => score(s)))
  let top = compared.filter(([, s]) => score(s) === best)
  if (!lead && (top.length !== 1 || best < 3)) top = []
  const outcomes = lead ? compared.map(([key]) => comparisons[key]?.outcome) : []
  return {
    investigation_id: investigationId,
    status: !lead
      ? 'no_ai_answer'
      : compared.length === 0
        ? 'cannot_compare'
        : outcomes.includes('challenger_better')
          ? 'disagrees'
          : 'agrees',
    compared: outcomes.length,
    equal: outcomes.filter((outcome) => outcome === 'equal').length,
    rivals: top.map(([key, s]) => ({
      service: s.category === 'no_clear_fault' ? null : s.service,
      category: s.category,
      found: s.found,
      total_signs: s.signs.length,
      text: comparisons[key]?.text ?? '',
    })),
  }
}
