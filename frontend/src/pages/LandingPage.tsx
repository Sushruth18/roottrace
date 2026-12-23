import { useId, type ReactNode } from 'react'
import { Link } from 'react-router'

import { AppScreenshot } from '@/components/landing/AppScreenshot'
import { HeroTrace } from '@/components/landing/HeroTrace'
import { LandingHeader } from '@/components/landing/LandingHeader'
import { Band, LandingSection, Prose } from '@/components/landing/LandingSection'
import { RealRun } from '@/components/landing/RealRun'
import { Button } from '@/components/ui/button'
import { INC17 } from '@/landing/inc0017'
import { landingResults } from '@/landing/results'
import { PRODUCT_NAME } from '@/lib/brand'
import { pageTitle } from '@/lib/pageTitle'

/**
 * The landing page at /: what Hypocenter does, the real app, one real run, how it works, the evaluation
 * result, what it won't do and its limits. It stands alone: no API call, none of the app's code, works with
 * the backend off. Every number comes from src/landing/inc0017.ts or the bundled evaluation report.
 * Rhythm: floor and white tile bands alternate (DESIGN.md, Landing page).
 */

const results = landingResults()

function OpenTheApp() {
  return (
    <Button asChild>
      <Link to="/inbox">Open the app</Link>
    </Button>
  )
}

function Hero() {
  return (
    <div className="mx-auto max-w-[1180px] px-6 max-sm:px-4">
      <div className="grid items-center gap-x-16 gap-y-10 pt-16 pb-20 max-sm:pt-10 max-sm:pb-14 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <h1 className="type-display text-foreground">Find where it started.</h1>
          <p className="max-w-[34rem] text-[20px] leading-[1.45] font-[450] text-foreground">
            {PRODUCT_NAME} turns an alert storm into one incident, names the likely cause with evidence you can open, and
            waits for a person to approve the fix.
          </p>
          <div className="flex flex-wrap gap-3">
            <OpenTheApp />
            <Button asChild variant="outline">
              <a href="#real-run">See a real run</a>
            </Button>
          </div>
        </div>
        <HeroTrace />
      </div>
    </div>
  )
}

function TheName() {
  return (
    <Band tile>
      <LandingSection title="The name" quietTitle className="gap-4">
        <p className="text-[clamp(28px,4.4vw,52px)] leading-[1.08] font-bold tracking-[-0.02em] [font-stretch:108%] text-balance">
          <span className="text-muted-foreground">The epicenter is where the damage shows. </span>
          <span className="text-foreground">The hypocenter is where it started.</span>
        </p>
      </LandingSection>
    </Band>
  )
}

const HOW: { title: string; body: string }[] = [
  {
    title: 'Group',
    body: 'Alerts that arrive close together, on services that call one another, become one incident instead of many pages.',
  },
  {
    title: 'Gather',
    body: 'It reads the metrics, logs, traces, Kubernetes events and recent changes around the incident, scores every service, and gives each item an ID such as E-V-001.',
  },
  {
    title: 'Explain',
    body: 'A model ranks the likely causes from that evidence alone, citing an ID for each claim. A checker drops any ID the model made up and marks which citations fit.',
  },
  {
    title: 'Approve and verify',
    body: 'The fix runs first as a dry run. A person reads the change and approves it; then the executor runs it and watches errors, latency and alerts until the service is healthy.',
  },
]

function HowItWorks() {
  return (
    <Band tile>
      <LandingSection id="how-it-works" title="How it works">
        <ol className="grid gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-4">
          {HOW.map((step, i) => (
            <li key={step.title} className="flex min-w-0 flex-col gap-2 border-t-[1.5px] border-line-strong pt-4">
              <p aria-hidden="true" className="font-mono text-[13px] font-medium text-muted-foreground">
                {i + 1}
              </p>
              <h3 className="text-[20px] leading-tight font-bold text-foreground">{step.title}</h3>
              <p className="text-[15px] leading-normal text-foreground">{step.body}</p>
            </li>
          ))}
        </ol>
      </LandingSection>
    </Band>
  )
}

interface BarRow {
  label: string
  value: number
  text: string
  /** The bar's fill: a colour token class. The name and value stay in text, so colour is never the only cue. */
  fill: string
}

/**
 * Plain bars on one scale: the full width is `scale`. A 4px rounded end, anchored to a line-strong baseline;
 * Hypocenter's fill is `link`, the baseline's `ink-muted`, both 3:1 or more on the floor and the tile in both
 * themes. The name and the value are text above each bar, so nothing rests on colour or the bar alone.
 */
function Bars({ title, scaleNote, scale, rows }: { title: string; scaleNote: string; scale: number; rows: BarRow[] }) {
  const titleId = useId()
  return (
    <div role="group" aria-labelledby={titleId} className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h3 id={titleId} className="text-[20px] leading-tight font-bold text-foreground">
          {title}
        </h3>
        <p className="text-[13px] text-muted-foreground">{scaleNote}</p>
      </div>
      <ul className="flex flex-col gap-4">
        {rows.map((row) => (
          <li key={row.label} className="flex flex-col gap-1.5">
            <p className="flex flex-wrap items-baseline justify-between gap-x-4 text-[15px]">
              <span className="font-bold text-foreground">{row.label}</span>
              <span className="text-foreground">{row.text}</span>
            </p>
            <div aria-hidden="true" className="h-3 border-l-[1.5px] border-line-strong">
              <div
                data-bar={row.label}
                className={`h-full rounded-r-[4px] ${row.fill}`}
                style={{ width: `${(row.value / scale) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Results() {
  const { ours, baseline } = results
  const attempts = results.attempts === 1 ? 'one attempt each' : `${results.attempts} attempts each`
  const runScale = Math.max(ours.total, baseline.total)
  const tokenScale = Math.max(ours.inputTokensMean ?? 0, baseline.inputTokensMean ?? 0)
  const fill = (s: typeof ours) => (s === ours ? 'bg-link' : 'bg-ink-muted')
  return (
    <Band>
      <LandingSection id="results" title="Results">
        <Prose>
          We ran {PRODUCT_NAME} and a raw-log baseline on the same recorded incidents from our test shop. The baseline
          gives the same model only the error log lines and the alert list; {PRODUCT_NAME} gives it the evidence it
          gathered.
        </Prose>
        <div data-results className="grid gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <div className="flex min-w-0 flex-col gap-8">
            <Bars
              title="Right cause first"
              scaleNote={`Runs with a known cause. Same scale: the full width is ${runScale} runs.`}
              scale={runScale}
              rows={[ours, baseline].map((s) => ({
                label: s.label,
                value: s.correct,
                text: `${s.correct} of ${s.total} (${s.percent}%)`,
                fill: fill(s),
              }))}
            />
            <Bars
              title="Input tokens per run, on average"
              scaleNote="Same scale: the full width is the larger of the two. Fewer tokens cost less."
              scale={tokenScale}
              rows={[ours, baseline].map((s) => ({
                label: s.label,
                value: s.inputTokensMean ?? 0,
                text: s.inputTokens ?? 'not reported',
                fill: fill(s),
              }))}
            />
          </div>
          <div className="flex min-w-0 flex-col gap-4 lg:border-l lg:pl-8">
            <Prose className="font-bold">
              That is a small sample: one run moves a rate by about {results.pointsPerRun} points, so read it as a
              direction, not a proven difference.
            </Prose>
            <Prose>
              {results.runs} runs per system, {attempts}, on {results.models.join(' and ')}. The run above used{' '}
              {INC17.cause.model.value}.
            </Prose>
            <p className="text-[15px]">
              <Link to="/evaluation" className="font-bold text-link underline-offset-4 hover:underline">
                See the full evaluation, misses included
              </Link>
            </p>
          </div>
        </div>
      </LandingSection>
    </Band>
  )
}

function Points({ items }: { items: { lead: string; body: ReactNode }[] }) {
  return (
    <ul className="flex flex-col">
      {items.map((item) => (
        <li key={item.lead} className="flex flex-col gap-1 border-t py-4 first:border-t-0 first:pt-0">
          <p className="text-[17px] font-bold text-foreground">{item.lead}</p>
          <p className="max-w-prose text-[15px] leading-normal text-foreground">{item.body}</p>
        </li>
      ))}
    </ul>
  )
}

function WontDoAndLimits() {
  return (
    <Band tile>
      <div className="grid gap-x-16 gap-y-12 lg:grid-cols-2">
        <LandingSection title="What it won’t do">
          <Points
            items={[
              {
                lead: 'Change your cluster without a person’s approval.',
                body: 'Only its executor can write to Kubernetes, and the executor refuses any action that lacks a signed approval for that exact action.',
              },
              {
                lead: 'Ask you to approve blind.',
                body: 'The approver sees the dry run of the exact change first, and the approval is bound to it: if the deployment has changed since, the executor refuses and asks for a new dry run.',
              },
              {
                lead: 'Keep a decision off the record.',
                body: 'Every review, approval, rejection and executor step goes into an audit log in which each entry carries the hash of the one before, so an entry that was altered shows when the log is checked.',
              },
            ]}
          />
        </LandingSection>
        <LandingSection title="Honest limits">
          <Points
            items={[
              {
                lead: 'It is a hackathon prototype.',
                body: 'Built for Code Red 2026. It is not production-ready.',
              },
              {
                lead: 'It has been tested only on our own shop.',
                body: 'Every run, the evaluation included, is on ShopLite, a small test shop we built, with faults we injected and the right answers written down by us.',
              },
              {
                lead: 'Rollback is the only fix it can run.',
                body: 'Restart, scale and config revert are in its catalog but switched off. Anything else is for a person to do.',
              },
            ]}
          />
        </LandingSection>
      </div>
    </Band>
  )
}

function Closing() {
  return (
    <Band>
      <LandingSection title="See it for yourself">
        <div className="flex flex-col items-start gap-6">
          <Prose>Open the app for the Inbox, the incidents with their evidence, the evaluation and the audit log.</Prose>
          <OpenTheApp />
        </div>
      </LandingSection>
    </Band>
  )
}

export function LandingPage() {
  return (
    <div className="flex min-h-svh flex-col">
      <title>{pageTitle('Find where it started')}</title>
      <LandingHeader />
      <main id="main-content" className="w-full flex-1">
        <Hero />
        <TheName />
        <Band>
          <AppScreenshot />
        </Band>
        <RealRun />
        <HowItWorks />
        <Results />
        <WontDoAndLimits />
        <Closing />
      </main>
      <footer className="border-t bg-tile px-6 py-6 max-sm:px-4">
        <p className="mx-auto max-w-[1180px] text-[13px] text-muted-foreground">
          {PRODUCT_NAME}, a hackathon prototype. Built for Code Red 2026.
        </p>
      </footer>
    </div>
  )
}
