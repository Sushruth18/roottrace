import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { HeroTrace } from '@/components/landing/HeroTrace'
import { LandingHeader } from '@/components/landing/LandingHeader'
import { LandingSection, Prose } from '@/components/landing/LandingSection'
import { RealRun } from '@/components/landing/RealRun'
import { Button } from '@/components/ui/button'
import { INC17 } from '@/landing/inc0017'
import { landingResults, type SystemResult } from '@/landing/results'
import { PRODUCT_NAME } from '@/lib/brand'
import { pageTitle } from '@/lib/pageTitle'

/**
 * The landing page at /: what Hypocenter does, one real run, how it works, the evaluation result, what it
 * won't do and its limits. It stands alone: no API call, none of the app's code, works with the backend off.
 * Every number comes from src/landing/inc0017.ts or the bundled evaluation report. Rules: DESIGN.md, Landing page.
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
    <LandingSection id="how-it-works" title="How it works">
      <ol className="grid gap-x-8 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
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
  )
}

function Rate({ system, note }: { system: SystemResult; note: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-2 border-t-[1.5px] border-line-strong pt-4">
      <p className="text-[15px] font-bold text-foreground">{system.label}</p>
      <p className="type-display text-foreground">{system.percent}%</p>
      <p className="text-[15px] text-muted-foreground">
        Right cause first in {system.correct} of {system.total} runs with a known cause. {note}
      </p>
    </div>
  )
}

function Results() {
  const { ours, baseline } = results
  const attempts = results.attempts === 1 ? 'one attempt each' : `${results.attempts} attempts each`
  return (
    <LandingSection id="results" title="Results">
      <Prose>
        We ran {PRODUCT_NAME} and a raw-log baseline on the same recorded incidents from our test shop. The baseline gives
        the same model only the error log lines and the alert list; {PRODUCT_NAME} gives it the evidence it gathered.
      </Prose>
      <div className="grid gap-x-12 gap-y-8 sm:grid-cols-2 lg:max-w-4xl">
        <Rate system={ours} note={`Input tokens per run, on average: ${ours.inputTokens}.`} />
        <Rate system={baseline} note={`Input tokens per run, on average: ${baseline.inputTokens}.`} />
      </div>
      <div className="flex max-w-prose flex-col gap-3">
        <Prose>
          {results.runs} runs per system, {attempts}, on {results.models.join(' and ')}. The run above used{' '}
          {INC17.cause.model.value}.
        </Prose>
        <Prose className="font-bold">
          That is a small sample: one run moves a rate by about {results.pointsPerRun} points, so read it as a direction,
          not a proven difference.
        </Prose>
        <p className="text-[15px]">
          <Link to="/evaluation" className="font-bold text-link underline-offset-4 hover:underline">
            See the full evaluation, misses included
          </Link>
        </p>
      </div>
    </LandingSection>
  )
}

function Points({ items }: { items: { lead: string; body: ReactNode }[] }) {
  return (
    <ul className="flex max-w-3xl flex-col">
      {items.map((item) => (
        <li key={item.lead} className="flex flex-col gap-1 border-t py-5 first:border-t-0 first:pt-0">
          <p className="text-[17px] font-bold text-foreground">{item.lead}</p>
          <p className="max-w-prose text-[15px] leading-normal text-foreground">{item.body}</p>
        </li>
      ))}
    </ul>
  )
}

function WontDo() {
  return (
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
  )
}

function Limits() {
  return (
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
  )
}

function Closing() {
  return (
    <LandingSection title="See it for yourself">
      <div className="flex flex-col items-start gap-6">
        <Prose>Open the app for the Inbox, the incidents with their evidence, the evaluation and the audit log.</Prose>
        <OpenTheApp />
      </div>
    </LandingSection>
  )
}

export function LandingPage() {
  return (
    <div className="flex min-h-svh flex-col">
      <title>{pageTitle('Find where it started')}</title>
      <LandingHeader />
      <main id="main-content" className="mx-auto w-full max-w-[1180px] flex-1 px-6 max-sm:px-4">
        <Hero />
        <LandingSection title="The name">
          <Prose className="text-[20px] leading-[1.45]">
            In an earthquake, the epicenter is where the damage shows, on the surface. The hypocenter is where it started,
            below it, and that is what {PRODUCT_NAME} looks for.
          </Prose>
        </LandingSection>
        <RealRun />
        <HowItWorks />
        <Results />
        <WontDo />
        <Limits />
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
