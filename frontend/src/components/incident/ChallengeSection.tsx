import { useId, type ReactNode } from 'react'
import { CircleHelpIcon, EyeIcon, EyeOffIcon, XIcon, type LucideIcon } from 'lucide-react'

import { CitationChip } from '@/components/incident/CitationChip'
import { LoadFailed } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useAiTimes } from '@/lib/aiTextTimes'
import {
  CHALLENGE_CATEGORIES,
  completePick,
  isAiAnswer,
  serviceMatters,
  suspectParts,
  type ChallengeForm,
} from '@/lib/challenge'
import type { SelectEvidence } from '@/lib/openEvidence'
import { useChallenge } from '@/lib/queries'
import { capitalize, humanize } from '@/lib/statusStyles'
import type { ChallengeSign, ChallengeSuspect, FaultCategory, HypothesisView, Service, SignState } from '@/types/api'
import { SERVICES } from '@/types/domain'

// Never green, and no tick: a rule matched an item, nobody verified a cause. "No data" is dashed: nothing was seen
// either way, so it must not look like a finding.
const STATES: Record<SignState, { word: string; Icon: LucideIcon; className: string }> = {
  found: { word: 'Found', Icon: EyeIcon, className: 'border-ink text-ink' },
  not_seen: { word: 'Not seen', Icon: EyeOffIcon, className: 'border-line-strong text-ink' },
  speaks_against: { word: 'Speaks against', Icon: XIcon, className: 'border-critical text-critical-text' },
  no_data: { word: 'No data', Icon: CircleHelpIcon, className: 'border-dashed border-line-strong text-ink-muted' },
}

// The order the groups are read in.
const GROUPS: readonly SignState[] = ['found', 'speaks_against', 'not_seen', 'no_data']

/** The tab's band and heading, with or without something to challenge. */
export function ChallengeFrame({ title, children }: { title: string; children: ReactNode }) {
  const headingId = useId()
  return (
    <Band as="section" tone="fog" className="flex-1" aria-labelledby={headingId}>
      <StreetColumn className="flex flex-col gap-6 pt-13 pb-15 max-[901px]:pt-10 max-[901px]:pb-12">
        <div>
          <h2 id={headingId} className="type-street-heading">
            {title}
          </h2>
          <p className="mt-2 text-[13px] text-ink-muted">
            Worked out locally by fixed rules from this incident&apos;s stored evidence. No AI is used here.
          </p>
        </div>
        {children}
      </StreetColumn>
    </Band>
  )
}

/** How many of the signs that could be checked were found. "No data" was not checked, so it is never counted. */
function Share({ suspect }: { suspect: ChallengeSuspect }) {
  const checkable = suspect.found + suspect.not_seen + suspect.speaks_against
  if (checkable === 0) return <p className="mt-1.5 mb-4 text-base font-bold">No sign could be checked</p>
  return (
    <div className="mt-1.5 mb-4">
      <p className="text-base font-bold">
        {suspect.found} of {checkable} checkable {checkable === 1 ? 'sign' : 'signs'} found (
        {Math.round((suspect.found / checkable) * 100)}%)
      </p>
      <p className="text-[13px] text-ink-muted">A share of signs, not a probability or a confidence score.</p>
    </div>
  )
}

function Sign({ sign, onSelectEvidence }: { sign: ChallengeSign; onSelectEvidence: SelectEvidence }) {
  const aiTimes = useAiTimes()
  return (
    <li>
      <div className="flex flex-col items-start gap-2">
      <p className="max-w-[60ch] text-[18px] leading-[1.35] font-bold wrap-anywhere">{sign.text}</p>
      <p className="max-w-[62ch] text-base wrap-anywhere">{aiTimes(sign.detail)}</p>
      {sign.evidence_ids.length > 0 ? (
        <ul aria-label="Evidence" className="flex flex-wrap gap-2">
          {sign.evidence_ids.map((id) => (
            <li key={id} className="flex">
              {/* A plain reference: the rule points at the item, the citation check has not looked at it. */}
              <CitationChip evidenceId={id} validEvidenceIds={new Set([id])} reference onSelect={onSelectEvidence} />
            </li>
          ))}
        </ul>
      ) : null}
      <p className="max-w-[62ch] text-[15px] wrap-anywhere text-ink-muted">Why we would expect it: {sign.why}</p>
      </div>
    </li>
  )
}

function SuspectColumn({
  title,
  note,
  suspect,
  onSelectEvidence,
}: {
  title: string
  note?: string
  suspect: ChallengeSuspect
  onSelectEvidence: SelectEvidence
}) {
  const headingId = useId()
  const { service, category } = suspectParts(suspect)
  return (
    <section aria-labelledby={headingId} className="flex min-w-0 flex-col">
      <h3 id={headingId} className="type-street-part">
        {title}
      </h3>
      <p className="mt-1.5 text-[18px] font-bold">
        {service ? (
          <>
            <span translate="no">{service}</span>, {category}
          </>
        ) : (
          capitalize(category)
        )}
      </p>
      {note ? <p className="text-[15px] text-ink-muted">{note}</p> : null}
      <Share suspect={suspect} />
      {suspect.signs.length === 0 ? (
        <p className="border-t-3 border-current pt-4.5 text-base">
          This names no cause, so there are no signs to look for.
        </p>
      ) : (
        <div className="flex flex-col border-t-2 border-current">
          {GROUPS.map((state) => {
            const signs = suspect.signs.filter((sign) => sign.state === state)
            if (signs.length === 0) return null
            const { word, Icon, className } = STATES[state]
            return (
              <div key={state} data-state={state} className="border-t border-rule py-4.5 first:border-t-0">
                <h4 className="mb-3">
                  <Badge variant="outline" className={className}>
                    <Icon aria-hidden />
                    {word}
                  </Badge>
                </h4>
                <ul className="flex list-disc flex-col gap-4.5 pl-5">
                  {signs.map((sign) => (
                    <Sign key={sign.key} sign={sign} onSelectEvidence={onSelectEvidence} />
                  ))}
                </ul>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

/**
 * The signs the AI's answer would leave and the signs another suspect would, side by side. Every state, count
 * and the comparing sentence come from the backend's rules; only the share of signs is worked out here.
 */
export function ChallengeSection({
  investigationId,
  answer,
  form,
  onChange,
  onSelectEvidence,
  fromRun = null,
}: {
  investigationId: string
  /** Rank 1, or null for a run without an answer: then there is one column. */
  answer: HypothesisView | null
  form: ChallengeForm
  onChange: (form: ChallengeForm) => void
  onSelectEvidence: SelectEvidence
  /** Which run this is about, when it is not the latest. */
  fromRun?: string | null
}) {
  const fieldId = useId()
  const { service, category } = form
  const pick = completePick(answer, service, category)
  const { data, isLoading, isError, error, refetch } = useChallenge(investigationId, answer?.id ?? null, pick)
  const matters = serviceMatters(category)
  // The backend's sentence unchanged; its first one, which says who does better, is in bold.
  const verdict = /^.*?[.](?=\s|$)/.exec(data?.comparison.text ?? '')?.[0] ?? ''

  return (
    <ChallengeFrame title={answer ? "Challenge the AI's answer" : 'Check a suspect'}>
        {fromRun ? <p className="text-base font-bold">{fromRun}</p> : null}
        <p className="max-w-[62ch] text-base">
          Pick the service and cause you suspect. The signs don&apos;t settle the cause.
        </p>

        <div role="group" aria-label="Your suspect" className="grid max-w-160 gap-4 sm:grid-cols-2">
          <div className="grid content-start gap-1.5">
            <Label htmlFor={`${fieldId}-service`}>Suspected service</Label>
            <Select
              value={matters ? service : ''}
              disabled={!matters}
              onValueChange={(value) => onChange({ ...form, service: value as Service })}
            >
              <SelectTrigger
                id={`${fieldId}-service`}
                className="w-full"
                aria-describedby={matters ? undefined : `${fieldId}-any`}
              >
                <SelectValue placeholder={matters ? 'Select service' : 'Any service'} />
              </SelectTrigger>
              <SelectContent>
                {SERVICES.map((svc) => {
                  const taken = isAiAnswer(answer, svc, category)
                  return (
                    <SelectItem key={svc} value={svc} disabled={taken}>
                      <span translate="no">{svc}</span>
                      {taken ? " (the AI's answer)" : null}
                    </SelectItem>
                  )
                })}
              </SelectContent>
            </Select>
            {matters ? null : (
              <p id={`${fieldId}-any`} className="text-[14px]">
                With no clear fault, the service does not matter.
              </p>
            )}
          </div>
          <div className="grid content-start gap-1.5">
            <Label htmlFor={`${fieldId}-category`}>Suspected cause</Label>
            <Select
              value={category}
              onValueChange={(value) => onChange({ ...form, category: value as FaultCategory })}
            >
              <SelectTrigger id={`${fieldId}-category`} className="w-full">
                <SelectValue placeholder="Select cause" />
              </SelectTrigger>
              <SelectContent>
                {CHALLENGE_CATEGORIES.map((cat) => {
                  const taken = isAiAnswer(answer, service, cat)
                  return (
                    <SelectItem key={cat} value={cat} disabled={taken}>
                      {humanize(cat)}
                      {taken ? " (the AI's answer)" : null}
                    </SelectItem>
                  )
                })}
              </SelectContent>
            </Select>
          </div>
        </div>

        {/* Always there, so a screen reader hears what each pick leads to. */}
        <div role="status" className="empty:hidden">
          {isLoading ? <p className="text-base">Checking the stored evidence…</p> : null}
          {data ? (
            <p className="rounded-chip border-3 border-ink px-5 py-4 text-[22px] leading-[1.4] wrap-anywhere">
              <b>{verdict}</b>
              {data.comparison.text.slice(verdict.length)}
            </p>
          ) : null}
        </div>

        {isError ? (
          <LoadFailed error={error} fallback="The signs could not be checked." onRetry={() => void refetch()} />
        ) : null}

        {data ? (
          <>
            <p className="max-w-[62ch] text-[15px] text-ink-muted">
              Not seen: the stored evidence does not show it. No data: we could not look, so it counts for neither side.
            </p>
            <div className="grid grid-cols-2 items-start gap-x-12.5 gap-y-10 max-[901px]:grid-cols-1">
              {data.answer ? (
                <SuspectColumn
                  title="If the AI's answer were true"
                  note={
                    answer?.status === 'human_corrected' ? "The AI's own answer, before it was corrected." : undefined
                  }
                  suspect={data.answer}
                  onSelectEvidence={onSelectEvidence}
                />
              ) : null}
              <SuspectColumn
                title="If your suspect were true"
                suspect={data.challenger}
                onSelectEvidence={onSelectEvidence}
              />
            </div>
          </>
        ) : null}
    </ChallengeFrame>
  )
}
