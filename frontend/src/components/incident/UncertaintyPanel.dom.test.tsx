// "What we don't know": a data gap that names an evidence ID shows a dashed chip, explained in words.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { UncertaintyPanel } from '@/components/incident/UncertaintyPanel'
import { s7Investigation } from '@/mocks/s7'

const NOTE = /cited in the text but not listed as supporting evidence/
const mount = (data_gaps: string[]) =>
  render(
    <UncertaintyPanel
      investigation={{ ...s7Investigation, data_gaps }}
      validEvidenceIds={new Set(s7Investigation.evidence_ids)}
      onSelectEvidence={() => {}}
    />,
  )

describe('the dashed-chip note in data gaps', () => {
  it('shows under the list when a gap has a dashed chip', () => {
    mount(['No per-currency metric beyond E-M-004.'])
    const chip = screen.getByRole('button', { name: /^E-M-004: cited, not listed as supporting/ })
    const note = screen.getByText(NOTE).closest('p') as HTMLElement
    expect(chip.closest('ul')?.nextElementSibling).toBe(note)
  })

  it('is absent when no gap names an evidence item', () => {
    mount(['No code diff for payment 1.5.0.'])
    expect(screen.queryByText(NOTE)).toBeNull()
  })
})
