import { EvalSection } from '@/components/evaluation/EvalSection'

const TERMS: [term: string, meaning: string][] = [
  ['Top-1', 'The first cause listed has the right service and the right fault category.'],
  ['Top-3', 'The right service and category is among the first three causes listed.'],
  ['dev', 'Runs used while the system was being built.'],
  ['test', 'Runs kept apart while the system was being built, so the fairer check.'],
  ['control', 'Runs that test restraint: no fault at all, or a real fault with a harmless change that must not be blamed.'],
]

/** One line for each word the results use. */
export function TermsList() {
  return (
    <EvalSection title="How to read this">
      <dl className="grid max-w-prose gap-x-6 gap-y-2.5 text-base sm:grid-cols-[5rem_1fr]">
        {TERMS.map(([term, meaning]) => (
          <div key={term} className="contents">
            <dt className="font-bold">{term}</dt>
            <dd>{meaning}</dd>
          </div>
        ))}
      </dl>
    </EvalSection>
  )
}
