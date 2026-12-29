import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import type { CodeTrigger } from '@/types/codefix'

export function CopyRecordValues({ examples, partial }: { examples: string[]; partial: boolean }) {
  const [feedback, setFeedback] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(examples.join('\n'))
      setFeedback(`Copied ${examples.length} displayed values.`)
    } catch {
      setFeedback('Could not copy the list. Select the displayed values to copy them manually.')
    }
  }
  return (
    <>
      {partial && <p>Copy list includes only the displayed values.</p>}
      <Button variant="line" onClick={() => void copy()}>
        Copy list
      </Button>
      <p role="status">{feedback}</p>
    </>
  )
}

export function CodeFixRecords({ trigger, children }: { trigger: CodeTrigger; children?: ReactNode }) {
  const examples = trigger.examples ?? []
  return (
    <div className="min-w-0 space-y-2">
      <h3 className="text-xl font-bold">Records observed during the incident</h3>
      <p>These values appeared in failing requests.</p>
      <p>
        Showing {examples.length} of {trigger.examples_total} examples
        {trigger.example_field && ` (${trigger.example_field})`}
      </p>
      {examples.length > 0 ? (
        <>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 font-mono">
            {examples.map((value, index) => (
              <li className="whitespace-pre-wrap wrap-anywhere" key={index}>
                {value || <i>Empty string</i>}
              </li>
            ))}
          </ul>
          {children}
        </>
      ) : (
        <p>No example values were supplied.</p>
      )}
      {(trigger.value === null || trigger.value === '') && (
        <p>
          Correcting the code leaves stored values unchanged. Any values still missing require a separate data
          repair.
        </p>
      )}
    </div>
  )
}
