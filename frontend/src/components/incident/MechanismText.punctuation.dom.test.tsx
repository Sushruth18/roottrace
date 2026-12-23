// A chip is an inline box, and a line may break between it and the full stop after it, which leaves the
// stop alone at the start of a line ("had no errors E-V-001" / "."). The chip and the punctuation that
// follows it are kept on one line.
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { MechanismText } from '@/components/incident/CitationChip'

function mount(text: string) {
  render(
    <MechanismText
      text={text}
      reference
      validEvidenceIds={new Set(['E-M-003', 'E-V-001'])}
      onSelectEvidence={() => {}}
    />,
  )
  return screen.getByText((_, el) => el?.tagName === 'P')
}

describe('punctuation after a chip', () => {
  it('stays on the line of the chip before it', () => {
    const p = mount('Catalog metrics (E-M-003) are flat and payment 1.4.0 pods had no errors (E-V-001).')
    const chip = screen.getByRole('button', { name: /E-V-001/ })
    const together = chip.closest('[data-keep-with-chip]')
    expect(together).not.toBeNull()
    expect(together!.textContent).toMatch(/E-V-001\.$/)
    expect(p.textContent).toBe('Catalog metrics E-M-003 are flat and payment 1.4.0 pods had no errors E-V-001.')
  })

  it('leaves a chip followed by a word as it was', () => {
    mount('Catalog metrics (E-M-003) are flat.')
    const chip = screen.getByRole('button', { name: /E-M-003/ })
    expect(chip.closest('[data-keep-with-chip]')).toBeNull()
  })
})
