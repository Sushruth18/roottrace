// The mock's results come from the backend's rules, for the evidence the mock shows.
import { expect, it } from 'vitest'

import { CHALLENGE_CATEGORIES, completePick } from '@/lib/challenge'
import { mockGetChallenge } from '@/mocks/challenge'
import { s7Investigation } from '@/mocks/s7'
import { SERVICES } from '@/types/domain'

it('has a result for every suspect the picker offers, citing only evidence the page has', async () => {
  const [lead] = s7Investigation.hypotheses
  const known = new Set<string>(s7Investigation.evidence_ids)
  for (const service of SERVICES) {
    for (const category of CHALLENGE_CATEGORIES) {
      const pick = completePick(lead, service, category)
      if (!pick) continue
      const result = await mockGetChallenge(s7Investigation.id, pick.service, pick.category)
      expect(result.answer?.hypothesis_id).toBe(lead.id)
      for (const sign of [...result.answer!.signs, ...result.challenger.signs]) {
        expect(sign.evidence_ids.filter((id) => !known.has(id))).toEqual([])
        if (sign.state === 'found' || sign.state === 'speaks_against') expect(sign.evidence_ids).not.toEqual([])
        if (sign.state === 'no_data') expect(sign.evidence_ids).toEqual([])
      }
    }
  }
})

it('refuses the AI\'s own answer, as the API does', async () => {
  await expect(mockGetChallenge(s7Investigation.id, 'payment', 'deployment_regression')).rejects.toMatchObject({ status: 422 })
})
