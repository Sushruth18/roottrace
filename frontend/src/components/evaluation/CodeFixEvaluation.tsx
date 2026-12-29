import { Band, StreetColumn } from '@/components/street/Band'
import { ScrollBox } from '@/components/layout/ScrollBox'
import report from '@/lib/codeFixResults.json'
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
type Bug = (typeof report.bugs)[number]
function outcome(bug: Bug, key: keyof typeof checks) {
  const value = bug.cells[key]?.value
  return ['yes', 'no', 'n/a', 'not run'].includes(value) ? value : 'Missing'
}
export function CodeFixEvaluation() {
  const { bugs, at, mode, runner } = report
  const reasons = new Map<string, Set<string>>()
  for (const bug of bugs)
    for (const key of keys) {
      const reason = bug.cells[key]?.reason
      if (reason) {
        const ids = reasons.get(reason) ?? new Set<string>()
        ids.add(bug.id)
        reasons.set(reason, ids)
      }
    }
  return (
    <Band tone="paper">
      <StreetColumn className="min-w-0 py-12">
        <EvalSection title="Code Fix evaluation" description={formatIstDateTime(at) + ' — ' + mode}>
          <p>
            {bugs.length} small, authored bugs with the service supplied. Draft acceptance checks form and
            safety. Execution checks marked “not run” have no result.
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
