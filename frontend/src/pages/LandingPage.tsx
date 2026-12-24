import { useEffect } from 'react'
import { Link } from 'react-router'

import { CloseTheCrack } from '@/components/landing/CloseTheCrack'
import { Layers } from '@/components/landing/Layers'
import { BrokenShop } from '@/components/landing/Shop'
import { Logo } from '@/components/layout/Logo'
import { evidenceLink, newError, newVersionPercent } from '@/landing/facts'
import { INC17 } from '@/landing/inc0017'
import { landingResults } from '@/landing/results'
import { PRODUCT_NAME } from '@/lib/brand'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { pageTitle } from '@/lib/pageTitle'
import '@/components/landing/landing.css'

/**
 * The landing page at /: "Follow the crack" (DESIGN.md, Landing page). It stands alone: no API call, none of
 * the app's code, works with the backend off, and looks the same in light and night. Every number comes from
 * src/landing/inc0017.ts or the bundled evaluation report.
 */

const { ours, baseline, attempts } = landingResults()

/** The phone's browser bar takes the page's own colour while it is open; the theme's comes back after. */
function usePageColour() {
  useEffect(() => {
    const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
    const floor = getComputedStyle(document.documentElement).getPropertyValue('--rt-land-floor').trim()
    if (!meta || !floor) return
    const before = meta.content
    meta.content = floor
    return () => {
      meta.content = before
    }
  }, [])
}

let opened = false

/**
 * Opens at the part the address names (/#results): this page is drawn after the browser has looked for it.
 * Once per page load, so coming Back from the app keeps the place the browser restores.
 */
function useOpenAtHash() {
  useEffect(() => {
    if (opened) return
    opened = true
    if (window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView()
  }, [])
}

const MENU = [
  { to: '/inbox', label: 'Inbox' },
  { to: '/evaluation', label: 'Evaluation' },
  { to: '/audit', label: 'Audit' },
]

function SkipLink() {
  return (
    <a
      href="#main-content"
      // Runs before the browser follows the hash, so the target is focusable by then.
      onClick={() => {
        const main = document.getElementById('main-content')
        if (main) focusableUntilBlur(main)
      }}
      className="land-skip sr-only focus:not-sr-only"
    >
      Skip to main content
    </a>
  )
}

/** On a phone the menu takes its own row under the logo. */
function Header() {
  return (
    <header className="land-col flex flex-wrap items-center gap-x-9 py-6 max-sm:pb-2">
      <Link to="/" translate="no" className="flex items-center gap-2.5 text-[20px] font-bold">
        <Logo className="size-7" />
        {PRODUCT_NAME}
      </Link>
      <nav aria-label="Main" className="flex gap-6 text-[16px] font-semibold max-sm:order-last max-sm:w-full">
        {MENU.map(({ to, label }) => (
          <Link key={to} to={to} className="py-3 underline-offset-4 hover:underline">
            {label}
          </Link>
        ))}
      </nav>
      <a href="#results" className="land-link ml-auto py-3 text-[16px] font-semibold">
        Does it work?
      </a>
    </header>
  )
}

function Hero() {
  return (
    <section className="land-scene land-hero z-2">
      <div className="land-col pt-6">
        <div className="land-scene-text land-stack">
          <h1 className="land-title land-title-hero">
            <span className="block">Everything’s shaking.</span> <span className="block">Follow the crack.</span>
          </h1>
          <p className="land-lead">
            When a website breaks, every part of it shakes at once. <span translate="no">{PRODUCT_NAME}</span> is an AI
            assistant that follows the damage down to where it started, shows you the proof, and suggests a fix.
          </p>
          <p className="sr-only">
            Picture an online shop, split in two and closed, with {INC17.incident.alertCount.value} alarms going off
            around it. A crack runs down from it, through three layers.
          </p>
          <div className="flex flex-wrap gap-3">
            <a href="#down" className="land-btn">
              Follow it down
            </a>
            <Link to="/inbox" className="land-btn land-btn-outline">
              Open the app
            </Link>
          </div>
        </div>
      </div>
      <div className="land-ground land-ground-left" />
      <div className="land-ground land-ground-right land-ground-dropped" />
      <div className="land-shop" aria-hidden="true">
        <div className="land-shake">
          <BrokenShop />
        </div>
      </div>
    </section>
  )
}

const RECORDS = [
  {
    name: 'Update history',
    source: INC17.change.at.source,
    text: 'A new version of Payments went live seconds before the first alarm.',
  },
  { name: 'Error log', source: INC17.log.line.source, text: `A new error appeared: “${newError}”.` },
  {
    name: 'Side-by-side check',
    source: INC17.versionSplit.newer.ratio5xx.source,
    text: `The new version failed ${newVersionPercent}% of the time. The old one never did.`,
  },
]

function Records() {
  return (
    <section className="land-on-dark bg-(--rt-land-ink)">
      <div className="land-col pt-[88px] pb-24">
        <div className="land-records-head">
          <h2 className="land-title">How do we know?</h2>
          <p className="text-[20px]">
            AI can make things up. So every point has to link to a real record that you can open. No record, and it
            doesn’t count.
          </p>
        </div>
        <ul className="land-records">
          {RECORDS.map((record) => (
            <li key={record.name}>
              <Link to={evidenceLink(record.source)} className="land-record">
                <span className="block font-mono text-[14px] font-medium">{record.name}</span>{' '}
                <span className="land-record-text block pt-1.5 text-[19px] leading-[1.35] font-bold">{record.text}</span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

interface BarProps {
  label: string
  /** The label is the product's name, which is never translated. */
  isName?: boolean
  correct: number
  total: number
  fill: string
}

function Bar({ label, isName = false, correct, total, fill }: BarProps) {
  return (
    <div>
      <p className="flex items-baseline justify-between gap-4 font-bold">
        <span translate={isName ? 'no' : undefined}>{label}</span>{' '}
        <span className="text-[44px] leading-[1.1]">
          {correct}
          <span className="sr-only"> of {total}</span>
        </span>
      </p>
      <div className="land-bar" aria-hidden="true">
        <div data-bar={label} className={fill} style={{ width: `${(correct / total) * 100}%` }} />
      </div>
    </div>
  )
}

function Results() {
  return (
    <section id="results" className="bg-(--rt-land-paper)">
      <div className="land-col land-results">
        <div className="min-w-0 flex-[1_1_520px]">
          <h2 className="land-title land-title-md">Does it work?</h2>
          <p className="mt-[18px] mb-[30px] max-w-[32em] text-[20px]">
            We broke our own test shop on purpose, then asked for the cause of {ours.total} recorded failures. Here’s how
            many each got right on its first answer.
          </p>
          <div className="grid gap-[22px]">
            <Bar label={ours.label} isName correct={ours.correct} total={ours.total} fill="bg-(--rt-land-cobalt)" />
            <Bar
              label="The same AI, given only the error logs and the alerts"
              correct={baseline.correct}
              total={baseline.total}
              fill="bg-(--rt-land-bar-muted)"
            />
          </div>
          <p className="mt-[22px]">
            <Link to="/evaluation" className="land-link font-bold">
              See the full evaluation, misses included
            </Link>
          </p>
        </div>
        <div className="min-w-0 flex-[1_1_300px]">
          <h3 className="mt-1.5 mb-3.5 text-[26px] leading-[1.2] font-bold">What it can’t do yet</h3>
          <p className="mb-3">
            It’s an early version, tested only on a small shop we made ourselves, with{' '}
            {attempts === 1 ? 'one try' : `${attempts} tries`} at each failure.
          </p>
          <p>The only fix it can carry out today is going back to an earlier version.</p>
        </div>
      </div>
    </section>
  )
}

function Footer() {
  return (
    <footer className="land-footer">
      <div className="land-col flex flex-wrap items-center justify-between gap-6 pt-[60px] pb-[50px]">
        <p className="flex-[1_1_460px] text-[clamp(28px,3.6vw,44px)] leading-[1.1] font-extrabold tracking-[-0.02em] text-balance">
          Find what broke. See the proof. Approve the fix.
        </p>
        <Link to="/inbox" className="land-btn land-btn-paper">
          Open the app
        </Link>
        <p className="flex-[1_1_100%] text-[15px]">
          The numbers come from a real test on our own shop. The drawings are illustrations. Uses Google’s Gemini. Built
          for Code Red 2026.
        </p>
      </div>
    </footer>
  )
}

export function LandingPage() {
  usePageColour()
  useOpenAtHash()
  return (
    <div className="rt-land">
      <title>{pageTitle('Everything’s shaking. Follow the crack')}</title>
      <SkipLink />
      <Header />
      <main id="main-content">
        <Hero />
        <Layers />
        <Records />
        <CloseTheCrack />
        <Results />
      </main>
      <Footer />
    </div>
  )
}
