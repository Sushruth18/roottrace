import { Band, StreetColumn } from '@/components/street/Band'
import { EvalSection } from './EvalSection'

export function CodeFixEvaluation({ sample }: { sample: boolean }) {
  return (
    <Band tone="paper">
      <StreetColumn className="py-12">
        <EvalSection title="Code Fix evaluation" description="Six-bug evaluation results are unavailable.">
          {sample && (
            <>
              <p>
                Sample layout. Checks, recorded misses and the rollback-only comparison await the evaluation
                report.
              </p>
              <table className="mt-4 w-full text-left">
                <caption className="sr-only">Pending Code Fix sample results</caption>
                <thead>
                  <tr>
                    <th scope="col">Sample bug</th>
                    <th scope="col">Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {Array.from({ length: 6 }, (_, index) => (
                    <tr className="border-t border-line" key={index}>
                      <th className="py-2" scope="row">
                        Bug {index + 1}
                      </th>
                      <td>Pending</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </EvalSection>
      </StreetColumn>
    </Band>
  )
}
