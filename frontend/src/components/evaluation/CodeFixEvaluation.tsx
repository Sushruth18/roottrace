import { Band, StreetColumn } from '@/components/street/Band'
import { ScrollBox } from '@/components/layout/ScrollBox'
import results from '@/lib/codeFixResults.json'
import { formatIstDateTime } from '@/lib/time'
import { EvalSection } from './EvalSection'

const checks = {
  line: 'Line right',
  trigger: 'Trigger right',
  draft: 'Draft accepted',
  before: 'New test failed before',
  after: 'New test passed after',
  old_tests: 'Old tests passed',
  kept: 'Feature kept',
}
const keys = Object.keys(checks) as (keyof typeof checks)[]

interface Bug {
  id: string
  service: string
  title: string
  cells: Record<string, { value: string; reason: string | null } | undefined>
  requests: { failing: number; working: number }
  rollback: { failures_stop: string; feature_lost: string }
}

/** The parts of codefix_eval/results.json that this page shows. */
export interface CodeFixReport {
  at: string
  mode: string
  runner: string
  bugs: Bug[]
}

/**
 * Notes that results.json does not hold. Source: codefix_eval/review_outcome.json, word for word, without the
 * opening verdict on the earlier review ("Right."). An AI wrote them from the test output of this run.
 */
const REVIEW: { decide: Record<string, string>; failed: Record<string, string> } = {
  decide: {
    b2: "The tests pass, and they prove nothing about the fee: 270 is the draft's own number, in the change and in its test. A person must supply the real fee.",
    b3: 'The error is gone, and the new test itself expects 0 packs for 100 units in stock. The score is yes; the answer to the customer is doubtful.',
    b4: 'The error is gone, and the new test itself expects a price of 0 per 100 g. The draft states that assumption; a person must decide on it.',
  },
  failed: {
    b5: 'The function raises the 400, the route catches it and answers 500, so the new test still fails with the fix.',
  },
}

function outcome(bug: Bug, key: keyof typeof checks) {
  const value = bug.cells[key]?.value ?? ''
  return ['yes', 'no', 'n/a', 'not run'].includes(value) ? value : 'Missing'
}
export function CodeFixEvaluation({ report = results }: { report?: CodeFixReport }) {
  const { bugs, at, mode, runner } = report
  const failures = bugs.flatMap((bug) =>
    keys.filter((key) => outcome(bug, key) === 'no').map((key) => ({ bug, key, reason: bug.cells[key]?.reason })),
  )
  // Only where the fix was tested and passed: otherwise "the tests pass" would be false.
  const decisions = bugs.filter((bug) => REVIEW.decide[bug.id] && outcome(bug, 'after') === 'yes')
  const reasons = new Map<string, Set<string>>()
  for (const bug of bugs)
    for (const key of keys) {
      const reason = bug.cells[key]?.reason
      if (reason && outcome(bug, key) !== 'no') {
        const ids = reasons.get(reason) ?? new Set<string>()
        ids.add(bug.id)
        reasons.set(reason, ids)
      }
    }
  return (
    <Band tone="paper">
      <StreetColumn className="min-w-0 py-12">
        <EvalSection title="Code Fix evaluation" description={formatIstDateTime(at) + ' — ' + mode}>
          <p className="font-bold">Six small bugs we wrote ourselves. Not a general success rate.</p>
          <p className="mt-2">
            The service was given. Draft acceptance checks form and safety. Checks marked “not run” have no result.
          </p>
          <ScrollBox label="Code Fix checks">
            <table className="my-4 w-full min-w-[960px] text-left text-base [&_th]:p-2 [&_td]:p-2">
              <thead>
                <tr>
                  <th>Bug and service</th>
                  {keys.map((k) => (
                    <th key={k}>{checks[k]}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {bugs.map((b) => (
                  <tr key={b.id} className="border-t border-line">
                    <th scope="row" className="max-w-72">
                      {b.id} — {b.service}
                      <span className="block font-normal">{b.title}</span>
                      <span className="block font-normal text-ink-muted">
                        {b.requests.failing} failing and {b.requests.working} working requests
                      </span>
                    </th>
                    {keys.map((k) => (
                      <td key={k} className={outcome(b, k) === 'no' ? 'text-critical-text font-bold' : ''}>
                        {outcome(b, k)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t border-line-strong">
                  <th>Yes / applicable</th>
                  {keys.map((k) => {
                    const values = bugs.map((b) => outcome(b, k))
                    return (
                      <td key={k}>
                        {values.filter((v) => v === 'yes').length} of {values.filter((v) => v !== 'n/a').length}
                      </td>
                    )
                  })}
                </tr>
              </tfoot>
            </table>
          </ScrollBox>
          {failures.length > 0 ? (
            <>
              <h3 className="mt-6 text-xl font-bold">What failed</h3>
              <ul aria-label="Failed Code Fix checks" className="mt-2 mb-4 flex max-w-prose flex-col gap-3">
                {failures.map(({ bug, key, reason }) => (
                  <li key={`${bug.id}-${key}`}>
                    <b className="text-critical-text">
                      {bug.id}: {checks[key]}
                    </b>
                    {' — '}
                    {reason ?? 'no reason was given'}.{key === 'after' && REVIEW.failed[bug.id] ? ` ${REVIEW.failed[bug.id]}` : ''}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          {decisions.length > 0 ? (
            <>
              <h3 className="mt-6 text-xl font-bold">Tests pass, but a person must decide on the value</h3>
              <ul aria-label="Values a person must decide" className="mt-2 flex max-w-prose flex-col gap-3">
                {decisions.map(({ id }) => (
                  <li key={id}>
                    <b>{id}:</b> {REVIEW.decide[id]}
                  </li>
                ))}
              </ul>
              <p className="mt-3 mb-4 text-ink-muted">These notes were written by an AI from the test output. They change no score.</p>
            </>
          ) : null}
          {[...reasons].map(([reason, ids]) => (
            <p key={reason}>
              {[...ids].join(', ')} —{' '}
              {reason === runner ? 'The execution runner was unavailable during this evaluation.' : reason}
            </p>
          ))}
          <h3 className="mt-6 text-xl font-bold">Rollback only</h3>
          <p>The same requests ran against the previous commit.</p>
          <table className="mt-3 w-full max-w-xl text-left">
            <thead>
              <tr>
                <th>Bug</th>
                <th>Failures stopped</th>
                <th>Feature lost</th>
              </tr>
            </thead>
            <tbody>
              {bugs.map((b) => (
                <tr key={b.id} className="border-t border-line">
                  <th scope="row">{b.id}</th>
                  <td>{b.rollback.failures_stop}</td>
                  <td>{b.rollback.feature_lost}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </EvalSection>
      </StreetColumn>
    </Band>
  )
}
