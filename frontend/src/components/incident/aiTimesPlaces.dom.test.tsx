// Two places that show AI-written text: a time the model wrote in UTC is shown in IST there too (DESIGN.md, Times).
import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { WhyBelieved } from '@/components/incident/HypothesisCard'
import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { AiTextAnchor } from '@/lib/aiTextTimes'
import { s7Investigation } from '@/mocks/s7'

const ids = new Set(s7Investigation.evidence_ids)
const ANCHOR = '2026-11-30T10:09:20Z'

it('the key uncertainty', () => {
  render(
    <AiTextAnchor value={ANCHOR}>
      <UncertaintyPanel
        investigation={{ ...s7Investigation, uncertainty: 'No traces before 14:41.' }}
        validEvidenceIds={ids}
        onSelectEvidence={() => {}}
      />
    </AiTextAnchor>,
  )
  expect(screen.getByText('No traces before 20:11 IST.')).toBeTruthy()
})

it('"Confirm by"', () => {
  render(
    <AiTextAnchor value={ANCHOR}>
      <WhyBelieved
        hypothesis={{ ...s7Investigation.hypotheses[0], confirm_by: 'Compare errors at 14:41.' }}
        validEvidenceIds={ids}
        onSelectEvidence={() => {}}
      />
    </AiTextAnchor>,
  )
  expect(screen.getByText('Compare errors at 20:11 IST.')).toBeTruthy()
})
