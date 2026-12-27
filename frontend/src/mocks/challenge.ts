/**
 * GET /investigations/{id}/challenge in mock mode. The results are the backend rules' own, worked out from the
 * mock evidence by scripts/gen-challenge-mock.mjs; nothing here decides what a sign says.
 */
import { ApiError } from '@/lib/apiError'
import generated from '@/mocks/challenge.gen.json'
import { mockGetInvestigation } from '@/mocks/store'
import type { Challenge, ChallengeAnswer, ChallengeSuspect, FaultCategory, Service } from '@/types/api'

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
