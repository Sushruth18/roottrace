import { codeTriggerValue } from '@/lib/codeTriggerValue'
import { ScrollBox } from '@/components/layout/ScrollBox'
import { Button } from '@/components/ui/button'
import { useEvidenceTrigger, type SelectEvidence } from '@/lib/openEvidence'
import type { EvidenceItem } from '@/types/api'
import type { CodeResponse, SnippetLine, DiffLine } from '@/types/codefix'

import { CodeFixRecords } from './CodeFixRecords'

const REPOS = new Map([['inventory', 'https://github.com/mrudu0510/shoplite']])

/** The failing line in the faulty release. Never a branch: main already holds the fix. */
function lineUrl({ service, location: l, change: c }: CodeResponse) {
  const repo = REPOS.get(service ?? '')
  if (!repo || !l?.line_confirmed || !c || !/^[0-9a-f]{7,40}$/i.test(c.new_commit)) return null
  return `${repo}/blob/${c.new_commit}/${l.path.split('/').map(encodeURIComponent).join('/')}#L${l.line}`
}

export function Source({
  lines,
  label,
  confirmed = false,
}: {
  lines: (SnippetLine | DiffLine)[]
  label: string
  confirmed?: boolean
}) {
  const width = lines.reduce((max, line) => Math.max(max, String(line.n).length), 2)
  return (
    <ScrollBox label={label} className="bg-diff-bg">
      <pre className="min-w-0 py-3 text-[15px] leading-7">
        {lines.map((line, i) => {
          const failing = confirmed && 'failing' in line && line.failing
          return (
            <span
              key={i}
              className={
                'grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 px-3 ' +
                (failing ? 'bg-critical-tint text-critical-text font-bold' : '')
              }
            >
              <span style={{ width: width + 'ch' }} className="min-w-7 select-none text-right">
                {line.n}
              </span>
              {failing && <span className="sr-only">Failing line </span>}
              <code className="whitespace-pre-wrap wrap-anywhere">{line.text}</code>
            </span>
          )
        })}
      </pre>
    </ScrollBox>
  )
}
export function CodeContext({
  code,
  evidence,
  onSelectEvidence,
  children,
}: {
  children?: React.ReactNode
  code: CodeResponse
  evidence: EvidenceItem[]
  onSelectEvidence: SelectEvidence
}) {
  const { location: l, trigger: t, change: c } = code
  const value = t ? codeTriggerValue(t.value) : ''
  const github = lineUrl(code)
  const log = evidence.find((e) => e.id === l?.evidence_id)
  const trigger = useEvidenceTrigger(log?.id ?? '')
  return (
    <>
      <section className="space-y-3">
        <h2 className="type-street-heading">Where it failed</h2>
        <dl className="flex flex-wrap gap-x-8 gap-y-2">
          <div>
            <dt className="text-base font-bold">Service</dt>
            <dd className="text-xl font-bold">{code.service ?? 'Service unavailable'}</dd>
          </div>
          {l && (
            <>
              <div className="min-w-0">
                <dt className="text-base font-bold">File</dt>
                <dd>
                  <code>{l.path}</code>
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-base font-bold">Function</dt>
                <dd>
                  <code>{l.function}</code>
                </dd>
              </div>
              <div>
                <dt className="text-base font-bold">{l.line_confirmed ? 'Confirmed line' : 'Reported line'}</dt>
                <dd className="font-bold">{l.line}</dd>
              </div>
            </>
          )}
        </dl>
        {code.status !== 'found' && (
          <strong>{code.status === 'partial' ? 'Partial code information' : 'Code unavailable'}</strong>
        )}
        {code.reason && <p>{code.reason}</p>}
        {!l ? (
          <p>No source location available.</p>
        ) : (
          <>
            {!l.line_confirmed && <strong>Related code, line not confirmed</strong>}
            <p>
              <strong className="block text-base">Runtime exception</strong>
              <code className="text-critical-text">{l.error}</code>
            </p>
            <h3 className="font-bold text-base">Source snippet</h3>
            {l.snippet.length ? (
              <Source lines={l.snippet} label="Source snippet" confirmed={l.line_confirmed} />
            ) : (
              <p>Source snippet unavailable.</p>
            )}
            {github && (
              <p>
                <a className="text-link underline" href={github} target="_blank" rel="noopener noreferrer">
                  View line {l.line} on GitHub
                </a>
              </p>
            )}
            {/* A partial read can also return false when Git could not compare the releases. */}
            <p>
              {l.added_by_release
                ? 'Added by this release'
                : code.status === 'found'
                  ? 'Not added by this release'
                  : 'Release attribution not confirmed'}
            </p>
            {log ? (
              <Button
                variant="line"
                {...trigger}
                onClick={(event) => onSelectEvidence(log.id, undefined, event.currentTarget)}
              >
                View log {log.id}
              </Button>
            ) : (
              <p>{l.evidence_id ? `Log ${l.evidence_id} not listed in this investigation.` : 'No log linked.'}</p>
            )}
          </>
        )}
      </section>
      <section className="space-y-3">
        <h2 className="type-street-heading">What triggered it</h2>
        {!t ? (
          <p>No trigger information available.</p>
        ) : (
          <>
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <dt className="font-bold text-base">Triggering field</dt>
                <dd>
                  <code>{t.field}</code>
                </dd>
              </div>
              <div>
                <dt className="font-bold text-base">Observed value</dt>
                <dd>
                  <code className="whitespace-pre-wrap">{value}</code>
                  {t.shown_as && t.shown_as !== value && (
                    <span className="block text-base">Shown as {t.shown_as}</span>
                  )}
                </dd>
              </div>
              <div className="border-l-2 border-line-strong pl-4">
                <dt className="text-base">Matching failed requests</dt>
                <dd className="text-2xl font-bold tabular-nums">
                  {t.failing_with_value} of {t.failing_total}
                </dd>
              </div>
              <div className="border-l-2 border-line-strong pl-4">
                <dt className="text-base">Matching successful requests</dt>
                <dd className="text-2xl font-bold tabular-nums">
                  {t.working_with_value} of {t.working_total}
                </dd>
              </div>
            </dl>
            <p className="text-base">Counts include only requests carrying this field.</p>
            <CodeFixRecords trigger={t}>{children}</CodeFixRecords>
          </>
        )}
      </section>
      <section className="space-y-3">
        <h2 className="type-street-heading">The change</h2>
        {!c ? (
          <p>No change information available.</p>
        ) : (
          <>
            <p>
              Old commit <code>{c.old_commit ?? 'Unknown'}</code> — New commit <code>{c.new_commit}</code>
            </p>
            <p>
              {c.author ?? 'Unknown author'} — {c.message ?? 'No commit message'}
            </p>
            <h3 className="text-xl font-bold">A rollback would remove</h3>
            {c.removed_by_rollback.length ? (
              <ul className="list-disc pl-6">
                {c.removed_by_rollback.map((x, i) => (
                  <li key={i}>{x}</li>
                ))}
              </ul>
            ) : (
              <p>No changes listed.</p>
            )}
          </>
        )}
      </section>
    </>
  )
}
