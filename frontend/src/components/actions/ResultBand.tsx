import { useEffect, useState, type Ref } from 'react'
import { AlertTriangleIcon, CheckIcon, XIcon } from 'lucide-react'

import { Band, StreetColumn } from '@/components/street/Band'
import { RepairGround, RepairShop } from '@/components/street/RepairScene'
import { REASON_GONE_CODE } from '@/lib/actionReason'
import { actionBand } from '@/lib/actionSteps'
import { actionPhase, latestSamples } from '@/lib/actionState'
import { configMapOutcome, doneLine, firstAlertToVerified, recoveredLine } from '@/lib/actionStory'
import { prefersReducedMotion } from '@/lib/answerReveal'
import { approverName, type PeopleById } from '@/lib/people'
import { PHASE_LABELS } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import type { ActionRecord } from '@/types/api'

interface ResultBandProps {
  action: ActionRecord
  /** "From the earlier run, started …" when an earlier run proposed the action. */
  fromRun?: string | null
  /** Names by user id, for who approved it. */
  people?: PeopleById
  /** The incident's first alert, for the time from it to verified. */
  firstAlertAt?: string | null
  /** The backend has closed the incident already. */
  incidentClosed?: boolean
  /** An investigation is running: Re-run is not available until it ends. */
  runInProgress?: boolean
  /** The result arrived while the page was open: the crack closes and the shop opens, once. */
  fresh?: boolean
  onShown?: () => void
  /** The band itself: brought into view when the result arrives. */
  ref?: Ref<HTMLElement>
}

const TOP = 'flex flex-col items-start gap-4 pt-12 pb-13 max-[901px]:pt-9 max-[901px]:pb-9'

/** How an action ended, as the top of its card. Nothing before the end. */
export function ResultBand(props: ResultBandProps) {
  switch (actionPhase(props.action)) {
    case 'verified':
      return <FinishedBand {...props} />
    case 'not_verified':
    case 'unknown':
    case 'failed':
      return <OutcomeBand {...props} />
    default:
      return null
  }
}

function EarlierRun({ children }: { children?: string | null }) {
  return children ? (
    <p data-earlier-run="" className="text-base font-bold">
      {children}
    </p>
  ) : null
}

/** The services the check watched, the one that was changed at the bottom, where the crack began. */
function checkedServices(action: ActionRecord): string[] {
  const others = latestSamples(action.verification)
    .map((sample) => sample.service)
    .filter((service) => service !== action.target)
  return [...others.reverse(), action.target]
}

/**
 * The end of a run the backend confirmed by remediation: the landing page's shop, mended and open, the crack closed.
 * Green is the tag's border and check icon only, the third place DESIGN.md allows ("Green, defined").
 */
function FinishedBand({ action, fromRun, people, firstAlertAt, incidentClosed = false, fresh = false, onShown, ref }: ResultBandProps) {
  // One that was there already is simply there; so is any under reduced motion.
  const [mended, setMended] = useState(() => !fresh || prefersReducedMotion())
  useEffect(() => {
    onShown?.()
  }, [onShown])
  useEffect(() => {
    if (mended) return
    // The broken shop has to be on screen for a frame, or there is nothing to move from.
    let second = 0
    const first = requestAnimationFrame(() => {
      second = requestAnimationFrame(() => setMended(true))
    })
    return () => {
      cancelAnimationFrame(first)
      cancelAnimationFrame(second)
    }
  }, [mended])

  const took = firstAlertToVerified(firstAlertAt, action.verified_at)
  const [headline, rest] = splitHeadline(recoveredLine(action))
  const approval = action.latest_approval?.decision === 'approve' ? action.latest_approval : null
  const who = approval ? approverName(people ?? new Map(), approval.user_id) : null

  return (
    <section ref={ref} aria-label="Finished" className="mend" data-mended={mended}>
      <Band tone={mended ? 'sky' : 'fog'} ground className="mend-scene" data-shop="">
        <StreetColumn className={TOP}>
          <div className="mend-text flex flex-col items-start gap-4">
            <EarlierRun>{fromRun}</EarlierRun>
            <h2 className="wrap-anywhere">
              <span className="type-street-title text-[clamp(32px,4vw,50px)]">{headline}</span>
              {rest ? <span className="type-street-part mt-2 block text-[24px]"> {rest}</span> : null}
            </h2>
            <h3 className="inline-flex items-center gap-2 rounded-chip border-3 border-healthy px-3 py-1 text-[17px] font-extrabold">
              <CheckIcon aria-hidden="true" className="size-5 text-healthy" strokeWidth={3.5} />
              Finished: {PHASE_LABELS.verified.toLowerCase()}
            </h3>
            <div className="flex flex-col gap-2 text-[18px] leading-normal wrap-anywhere">
              <p className="font-bold">{doneLine(action)}</p>
              {approval ? (
                who ? (
                  <p>
                    Approved by <b>{who}</b> at {formatIstDateTime(approval.created_at)}.
                  </p>
                ) : (
                  <p>Approved at {formatIstDateTime(approval.created_at)}.</p>
                )
              ) : null}
              {took ? <p>{took} from the first alert to verified.</p> : null}
              <p>
                Verified at {formatIstDateTime(action.verified_at)}. The services were healthy after the action; that
                shows recovery, not that the action is why.
              </p>
              <p>
                {incidentClosed
                  ? 'The incident is closed.'
                  : 'The incident closes by itself about 10 minutes after its alerts stop.'}
              </p>
            </div>
          </div>
        </StreetColumn>
        <RepairShop mendable />
      </Band>
      <RepairGround services={checkedServices(action)} />
    </section>
  )
}

/** "The services recovered: payment, …" as a headline and the rest of the sentence. */
function splitHeadline(line: string): [string, string | null] {
  const colon = line.indexOf(': ')
  return colon < 0 ? [line, null] : [line.slice(0, colon + 1), line.slice(colon + 2)]
}

const NOT_APPLIED = 'Nothing was changed in the cluster.'
const RERUN = 'choose Re-run investigation to get a new suggestion.'
const WAIT_FOR_RUN = 'wait for the investigation that is running. It may suggest a new action.'
const MAYBE_APPLIED = 'The change may have been applied. Check the Deployment before doing anything else.'
const NO_NEXT_STEP = 'No next step was recorded. Check the other ranked hypotheses before trying again.'

/**
 * Not verified, unknown and failed: the same band in a warning colour, with the reason and the next step. Never
 * green, never the mended shop or a closed crack. Unknown draws nothing: nobody knows how the shop is.
 */
function OutcomeBand({ action, fromRun, runInProgress = false, ref }: ResultBandProps) {
  const phase = actionPhase(action)
  const failed = phase === 'failed'
  const unknown = phase === 'unknown'
  const configMap = action.action_id === 'revert_configmap'
  const refused = failed && action.result?.outcome === 'refused' &&
    !(configMap && (action.result.configmap_restored || action.result.needs_inspection))
  const v = action.verification
  const result = action.result
  const Icon = failed ? XIcon : AlertTriangleIcon

  const reason = failed
    ? [result?.reason, result?.code && result.code !== REASON_GONE_CODE ? `(${result.code})` : null].filter(Boolean).join(' ') || 'No reason was recorded.'
    : (v?.reason ?? (unknown ? 'Recovery could not be checked.' : 'Recovery was not confirmed.'))
  const nextStep = configMap && (result?.needs_inspection || (failed && !refused))
    ? 'Inspect the ConfigMap and Deployment before taking further action.'
    : failed
      ? refused
        ? runInProgress
          ? WAIT_FOR_RUN
          : RERUN
        : MAYBE_APPLIED
      : (v?.next_step ?? NO_NEXT_STEP)

  return (
    <section ref={ref} aria-label="Outcome" className="mend">
      <Band tone={actionBand(action)} ground className="mend-scene" data-shop={unknown ? undefined : ''}>
        <StreetColumn className={TOP}>
          <div className="mend-text flex flex-col items-start gap-4">
            <EarlierRun>{fromRun}</EarlierRun>
            <h2 className="type-street-title flex items-start gap-[0.3em]">
              <Icon aria-hidden="true" className="mt-[0.06em] size-[0.85em] shrink-0" strokeWidth={3} />
              {PHASE_LABELS[phase]}
            </h2>
            {configMap ? <p className="max-w-prose text-[18px] leading-normal">{configMapOutcome(action)}</p> : null}
            <p className="max-w-[34em] text-[20px] leading-normal font-bold wrap-anywhere">{reason}</p>
            {configMap && phase !== 'failed' && v?.blockers?.length ? (
              <ul className="max-w-prose list-disc pl-5 text-base wrap-anywhere">
                {v.blockers.map(({ text }, i) => <li key={i}>{text}</li>)}
              </ul>
            ) : null}
            {refused ? <p className="text-[18px] leading-normal">{NOT_APPLIED}</p> : null}
            <p className="max-w-[36em] text-[18px] leading-normal wrap-anywhere">
              <b>Next step: </b>
              {nextStep}
            </p>
          </div>
        </StreetColumn>
        {unknown ? null : <RepairShop mendable={false} />}
      </Band>
      {unknown ? null : <RepairGround services={checkedServices(action)} />}
    </section>
  )
}
