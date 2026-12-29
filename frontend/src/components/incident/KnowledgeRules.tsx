import flowchart from '@/assets/knowledge-flowchart.svg'

/** How a solved failure is written down. Text only: it reads and routes nothing. */
export function KnowledgeRules() {
  return (
    <section className="min-w-0 space-y-4 border-t border-line-strong py-6 text-lg leading-normal wrap-anywhere">
      <h2 className="type-street-heading">Knowledge base rules</h2>
      <p className="max-w-prose">
        These rules define how a solved failure is written down. They do not route incidents: every incident goes
        through the normal diagnosis pipeline.
      </p>
      <h3 className="type-street-part">What qualifies</h3>
      <ul className="max-w-prose list-disc pl-5">
        <li>The code fix was proven by tests.</li>
        <li>No person rejected or corrected the diagnosis.</li>
      </ul>
      <h3 className="type-street-part">What an entry records</h3>
      <ul className="max-w-prose list-disc pl-5">
        <li>Signature: service, file, function, exception, trigger value and release.</li>
        <li>Root cause, rollback target, code change and test result.</li>
        <li>The incidents it came from.</li>
      </ul>
      <h3 className="type-street-part">How it may be used</h3>
      <ul className="max-w-prose list-disc pl-5">
        <li>An entry is a lead for a person to check against current evidence.</li>
        <li>It never approves, rolls back or changes anything.</li>
      </ul>
      <p className="max-w-prose">
        Where it helps: reproducible faults, where the same release and the same input fail the same way every time,
        such as an empty field reaching a calculation. It is weak for intermittent or load-related faults.
      </p>
      <img
        className="w-full max-w-4xl border border-line-strong"
        src={flowchart}
        alt="Design, not connected: a fault matching a proven entry would show the known fix for checking; any other goes through the diagnosis pipeline. A person approves either way."
      />
    </section>
  )
}
