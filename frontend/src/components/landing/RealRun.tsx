import { useRef, type ReactNode, type RefObject } from 'react'
import { Link } from 'react-router'

import { Band, LandingSection, Prose } from '@/components/landing/LandingSection'
import { StoryDrawing } from '@/components/landing/StoryDrawing'
import { STORY_H, STORY_W } from '@/landing/story'
import { INC17, type EvidenceId } from '@/landing/inc0017'
import { formatCount, percent } from '@/landing/format'
import { formatIstDate, formatIstTime } from '@/lib/time'
import { useStoryMode, useStoryStep } from '@/landing/useStory'
import { cn } from '@/lib/utils'

const id = INC17.incident.id.value
const alerts = INC17.alerts.map((a) => a.value)
const services = [...new Set(alerts.map((a) => a.service))]
const loudest = alerts.reduce((top, a) => ((a.ratioPercent ?? -1) > (top.ratioPercent ?? -1) ? a : top))
const change = INC17.change
const split = INC17.versionSplit
const v = INC17.verification

/** An evidence ID, as a link that opens that item in the incident (the app's evidence drawer). */
function Ev({ id: evidenceId }: { id: EvidenceId }) {
  return (
    <Link
      to={`/incidents/${id}?ev=${evidenceId}`}
      className="font-mono text-[13px] font-medium text-link underline-offset-4 hover:underline"
    >
      {evidenceId}
    </Link>
  )
}

/**
 * One step of the run. Beside the pinned drawing (`pinned`) its text and evidence stack in one column;
 * otherwise the step shows its own still drawing under its lead.
 */
function Step({
  n,
  title,
  lead,
  pinned,
  children,
}: {
  n: number
  title: string
  lead: ReactNode
  pinned: boolean
  children: ReactNode
}) {
  return (
    <li
      className={cn(
        'grid gap-x-12 gap-y-4 border-t py-6',
        pinned ? 'content-start last:min-h-[calc(50svh+96px)]' : 'md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]',
      )}
    >
      <div className="flex min-w-0 flex-col gap-2">
        <p aria-hidden="true" className="font-mono text-[13px] font-medium text-muted-foreground">
          {n} of 5
        </p>
        <h3 className="text-[20px] leading-tight font-bold text-foreground">{title}</h3>
        <p className="max-w-prose text-[15px] leading-normal text-foreground">{lead}</p>
        {pinned ? null : (
          <div className="mt-4 w-full max-w-[440px]">
            <StoryDrawing step={n} />
          </div>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-4">{children}</div>
    </li>
  )
}

/** A small heading over a piece of evidence: its ID, then what it is. */
function EvidenceNote({ evidenceId, children }: { evidenceId: EvidenceId; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <p className="flex flex-wrap items-baseline gap-x-2 text-[15px] text-foreground">
        <Ev id={evidenceId} />
        <span className="min-w-0">{children}</span>
      </p>
    </div>
  )
}

/**
 * The pinned drawing, beside the steps. It holds the step the reader is on, so a new step re-renders only
 * the drawing, never the steps and their evidence.
 */
function PinnedStory({ steps }: { steps: RefObject<HTMLOListElement | null> }) {
  const { step, instant } = useStoryStep(steps, true)
  return (
    <div className="min-w-0">
      {/*
        As tall as the screen below the header, with the drawing centred in it. It starts half a screen above
        the steps (beside the intro, which leaves this column empty), so it is already pinned and centred when
        step 1 reaches the middle of the screen; the last step is at least half a screen (and 96px) tall, so
        it stays pinned and centred while step 5 is read.
      */}
      <div className="pointer-events-none sticky top-[var(--rt-header-height,3.5rem)] mt-[calc(var(--rt-header-height,3.5rem)-50svh)] flex h-[calc(100svh-var(--rt-header-height,3.5rem))] items-center py-6">
        {/* The column's full width, unless the screen is too short for that: then as tall as fits. */}
        <div
          className="w-full"
          style={{ maxWidth: `calc((100svh - var(--rt-header-height, 3.5rem) - 48px) * ${STORY_W} / ${STORY_H})` }}
        >
          <StoryDrawing step={step} instant={instant} live />
        </div>
      </div>
    </div>
  )
}

/**
 * The run as a scroll story (DESIGN.md, Landing page). From 1100px, with motion allowed, one drawing is pinned
 * beside the steps and shows the step the reader is on; scrolling back up reverses it. Elsewhere each step has
 * its own still drawing. The steps are ordinary content either way.
 */
export function RealRun() {
  const pinned = useStoryMode()
  const steps = useRef<HTMLOListElement>(null)
  return (
    <Band rule>
    <LandingSection id="real-run" title={`A real run: ${id}`}>
      <div className="flex max-w-prose flex-col gap-3">
        <p className="text-[20px] leading-[1.45] font-semibold text-foreground">
          Order had the loudest alert. The fault started in payment.
        </p>
        <Prose>
          This is a fault we injected into our own test shop, ShopLite, on {formatIstDate(INC17.incident.firstAlertAt.value)}: a
          payment build, version {change.toVersion.value}, that we broke on purpose. Every number below is read from the
          incident’s record. Times are IST.
        </Prose>
        <Prose>
          We ran this fault twice that day. The alerts and the cause below are from the first round; the approval,
          rollback and recovery are from the second, after an earlier rollback had already been verified at{' '}
          {formatIstTime(INC17.rounds.earlierRollbackVerifiedAt.value)}. The second round’s alerts opened their own incident,{' '}
          <span className="whitespace-nowrap">{INC17.rounds.secondIncident.value}</span>.
        </Prose>
        <Prose>
          The investigation took from {formatIstTime(INC17.investigation.startedAt.value)} to{' '}
          {formatIstTime(INC17.investigation.finishedAt.value)}, including{' '}
          {INC17.investigation.timedOutCalls.value === 1 ? 'one model call' : `${INC17.investigation.timedOutCalls.value} model calls`}{' '}
          that timed out and was retried. People started each step up to the rollback by hand while testing, so the other
          gaps don’t show the tool’s speed; the recovery check after the rollback ran on its own.
        </Prose>
      </div>

      <div className={cn(pinned && 'grid grid-cols-[minmax(0,1fr)_minmax(0,460px)] gap-x-16 border-b')}>
      <ol ref={steps} data-story-steps="" className={cn('flex flex-col', !pinned && 'border-b')}>
        <Step
          n={1}
          pinned={pinned}
          title="The alerts"
          lead={
            <>
              {alerts.length} alerts from {services.length} services arrived between{' '}
              {formatIstTime(INC17.incident.firstAlertAt.value)} and {formatIstTime(INC17.incident.lastAlertAt.value)}. The loudest
              came from {loudest.service}.
            </>
          }
        >
          <ul aria-label={`The ${alerts.length} alerts of ${id}`} className="flex flex-col">
            {alerts.map((a) => (
              <li
                key={`${a.service}-${a.name}`}
                className="flex flex-col gap-1 border-t py-3 first:border-t-0 first:pt-0"
              >
                <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px]">
                  <span className="font-mono text-[13px] font-medium text-muted-foreground">{formatIstTime(a.startsAt)}</span>
                  <span className="font-bold text-foreground">{a.service}</span>
                  <span className="text-foreground">{a.name}</span>
                  <span className="text-muted-foreground">{a.severity}</span>
                  {a === loudest ? (
                    <span className="inline-flex h-6 items-center rounded-chip border-[1.5px] border-line-strong px-2 text-[13px] font-bold text-foreground">
                      Loudest
                    </span>
                  ) : null}
                </p>
                <p className="text-[14px] [font-stretch:92%] wrap-anywhere text-muted-foreground">{a.description}</p>
              </li>
            ))}
          </ul>
        </Step>

        <Step
          n={2}
          pinned={pinned}
          title="One incident"
          lead={
            <>
              Instead of {alerts.length} pages, one incident: the alerts arrived together, on services that call one
              another.
            </>
          }
        >
          <p className="flex flex-col gap-1">
            <span className="type-h1 text-foreground">1 incident</span>
            <span className="text-[15px] text-muted-foreground">
              {INC17.incident.alertCount.value} alerts from {INC17.incident.services.value.join(', ')}, grouped as{' '}
              <Link to={`/incidents/${id}`} className="font-medium text-link underline-offset-4 hover:underline">
                {id}
              </Link>
              .
            </span>
          </p>
        </Step>

        <Step
          n={3}
          pinned={pinned}
          title="The cause"
          lead={
            <>
              Hypocenter named {INC17.cause.service.value} {change.toVersion.value} as the likely cause, with{' '}
              {INC17.cause.confidenceLevel.value} confidence. The rollout landed at {formatIstTime(change.at.value)}, and the
              first alert came at {formatIstTime(INC17.incident.firstAlertAt.value)}. Order’s
              errors were payment’s, passed up the call. A checker confirmed that all {INC17.cause.citationsVerified.value}{' '}
              of its {INC17.cause.citations.value} citations exist and fit their claims; that is a check of the evidence,
              not proof of the answer.
            </>
          }
        >
          <EvidenceNote evidenceId="E-C-001">
            Payment rolled out from {change.fromVersion.value} to {change.toVersion.value} at {formatIstTime(change.at.value)}.
          </EvidenceNote>
          <EvidenceNote evidenceId="E-L-003">
            A new error line in payment from {formatIstTime(INC17.log.firstSeen.value)}, seen{' '}
            {INC17.log.priorWindowCount.value} times in the window before:{' '}
            <span className="font-mono text-[13px] wrap-anywhere">{INC17.log.line.value}</span>
          </EvidenceNote>
          <div className="flex min-w-0 flex-col gap-2">
            <EvidenceNote evidenceId="E-T-002">One failing request, traced from the top down:</EvidenceNote>
            <ol className="flex flex-col gap-1 border-l-[1.5px] border-line-strong pl-4 font-mono text-[13px] text-foreground">
              {INC17.trace.spans.value.map((s) => (
                <li key={s.service} className="flex flex-wrap gap-x-3">
                  <span className="font-medium">{s.service}</span>
                  <span className="wrap-anywhere">{s.operation}</span>
                  <span className={s.service === 'payment' ? 'font-bold text-critical-text' : undefined}>{s.status}</span>
                </li>
              ))}
            </ol>
          </div>
          <table className="w-full max-w-md text-left text-[14px] [font-stretch:92%]">
            <caption className="pb-2 text-left text-[15px] [font-stretch:100%] text-foreground">
              <span className="flex flex-wrap items-baseline gap-x-2">
                <Ev id="E-V-001" />
                <span>Payment requests and 5xx ratio by version</span>
              </span>
            </caption>
            <thead>
              <tr className="border-b border-line-strong text-[13px] font-bold text-muted-foreground">
                <th scope="col" className="py-2 pr-4 font-bold">
                  Version
                </th>
                <th scope="col" className="py-2 pr-4 text-right font-bold">
                  Requests
                </th>
                <th scope="col" className="py-2 text-right font-bold">
                  5xx ratio
                </th>
              </tr>
            </thead>
            <tbody>
              {[split.older, split.newer].map((row) => (
                <tr key={row.version.value} className="h-9 border-b">
                  <td className="py-2 pr-4 font-mono text-[13px] font-medium text-foreground">{row.version.value}</td>
                  <td className="py-2 pr-4 text-right text-foreground">{formatCount(row.requests.value)}</td>
                  <td
                    className={
                      row.ratio5xx.value > 0
                        ? 'py-2 text-right font-bold text-critical-text'
                        : 'py-2 text-right text-foreground'
                    }
                  >
                    {percent(row.ratio5xx.value)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-[13px] text-muted-foreground">Written by {INC17.cause.model.value}</p>
        </Step>

        <Step
          n={4}
          pinned={pinned}
          title="A person approves"
          lead={
            <>
              A person confirmed the cause at {formatIstTime(INC17.review.at.value)}. The proposed fix, rolling payment back to{' '}
              {change.fromVersion.value}, ran first as a dry run on the cluster’s API server. The approver read the change
              and typed the target’s name, <span className="font-mono text-[13px]">{INC17.approval.typedTarget.value}</span>,
              to approve it at {formatIstTime(INC17.approval.at.value)}.
            </>
          }
        >
          <figure className="flex min-w-0 flex-col gap-2">
            <pre className="rounded-control border bg-diff-bg p-4 font-mono text-[13px] leading-relaxed whitespace-pre-wrap wrap-anywhere">
              {INC17.dryRun.lines.value.map((line) => (
                <span
                  key={line}
                  className={line.startsWith('+') ? 'block font-bold text-diff-added' : 'block text-diff-removed'}
                >
                  {line}
                </span>
              ))}
            </pre>
            <figcaption className="text-[13px] text-muted-foreground">
              Part of the dry run the approver read; its two annotation lines are left out.
            </figcaption>
          </figure>
        </Step>

        <Step
          n={5}
          pinned={pinned}
          title="Verified recovery"
          lead={
            <>
              The executor rolled payment back at {formatIstTime(INC17.execution.at.value)}. A machine check then watched{' '}
              {v.services.value.join(', ')} until each of them held under {percent(v.maxErrorRatio.value)} 5xx and{' '}
              {v.maxP95Seconds.value} s p95, with no alert firing, for {v.stableSeconds.value} s.
            </>
          }
        >
          <dl className="grid max-w-md grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-[15px]">
            <dt className="text-muted-foreground">Rolled back</dt>
            <dd className="font-mono text-[13px] font-medium text-foreground">{formatIstTime(INC17.execution.at.value)}</dd>
            <dt className="text-muted-foreground">Healthy from</dt>
            <dd className="font-mono text-[13px] font-medium text-foreground">{formatIstTime(v.healthySince.value)}</dd>
            <dt className="text-muted-foreground">Verified</dt>
            <dd className="font-mono text-[13px] font-medium text-foreground">{formatIstTime(v.verifiedAt.value)}</dd>
          </dl>
        </Step>
      </ol>
      {pinned ? <PinnedStory steps={steps} /> : null}
      </div>

      <p className="text-[15px]">
        <Link to={`/incidents/${id}`} className="font-bold text-link underline-offset-4 hover:underline">
          Open {id} in the app
        </Link>
      </p>
    </LandingSection>
    </Band>
  )
}
