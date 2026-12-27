import { useEffect } from 'react'
import { Link } from 'react-router'

import { CloseTheCrack } from '@/components/landing/CloseTheCrack'
import { Layers } from '@/components/landing/Layers'
import { Moon } from '@/components/landing/Moon'
import { Records } from '@/components/landing/Records'
import { BrokenShop } from '@/components/landing/Shop'
import { Logo } from '@/components/layout/Logo'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { INC30 } from '@/landing/inc0030'
import { landingResults } from '@/landing/results'
import { PRODUCT_NAME } from '@/lib/brand'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { pageTitle } from '@/lib/pageTitle'
import { syncThemeColor } from '@/lib/themeColor'
import { useTheme } from '@/lib/useTheme'
import '@/components/landing/landing.css'

/**
 * The landing page at /: "Follow the crack" (DESIGN.md, Landing page). It stands alone: it loads none of the
 * app's data code and works with the backend off. Its one request is sent when a record is opened (inApp.ts).
 * It follows the app's theme. Every number comes from src/landing/inc0030.ts or the bundled evaluation report.
 */

const { ours, baseline, recordings, tries, sameTries, measuredOn } = landingResults()

/** The phone's browser bar takes the page's own colour, in either theme. In the app TopNav sets that page's. */
function usePageColour() {
  const { theme } = useTheme()
  useEffect(() => syncThemeColor('--rt-land-floor'), [theme])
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
    if (window.location.hash) {
      // The page scrolls smoothly for its own links; opening at an address is not a journey.
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ behavior: 'instant' })
    }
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
      <div className="ml-auto flex items-center gap-3.5">
        <a href="#results" className="land-link py-3 text-[16px] font-semibold">
          Does it work?
        </a>
        <ThemeSwitch />
      </div>
    </header>
  )
}

function Hero() {
  return (
    <section className="land-scene land-hero z-2">
      <Moon />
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
            Picture an online shop, split in two and closed, with {INC30.incident.alertCount.value} alarms going off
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

interface BarProps {
  label: string
  /** The label is the product's name, which is never translated. */
  isName?: boolean
  correct: number
  total: number
  /** With several tries at each failure the total is not the number of failures, so it stands beside the score. */
  showTotal: boolean
  fill: string
}

function Bar({ label, isName = false, correct, total, showTotal, fill }: BarProps) {
  return (
    <div>
      <p className="flex items-baseline justify-between gap-4 font-bold">
        <span translate={isName ? 'no' : undefined}>{label}</span>{' '}
        <span className="text-[44px] leading-[1.1]">
          {correct}
          <span className={showTotal ? 'text-[20px]' : 'sr-only'}> of {total}</span>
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
            We broke our own test shop on purpose, then asked for the cause of {recordings} recorded failures
            {tries === 1
              ? '. Here’s how many each got right on its first answer.'
              : `, ${sameTries ? '' : 'up to '}${tries} times each. Here’s how many of all those answers were right.`}
          </p>
          <div className="grid gap-[22px]">
            <Bar
              label={ours.label}
              isName
              correct={ours.correct}
              total={ours.total}
              showTotal={tries > 1}
              fill="bg-(--rt-land-cobalt)"
            />
            <Bar
              label="The same AI, given only the error logs and the alerts"
              correct={baseline.correct}
              total={baseline.total}
              showTotal={tries > 1}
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
            {tries === 1 ? 'one try' : `${sameTries ? '' : 'up to '}${tries} tries`} at each failure.
          </p>
          <p className="mb-3">
            It can carry out two fixes today: going back to an earlier version, or putting a changed setting back.
          </p>
          <p>These scores were measured on {measuredOn}, before the latest changes.</p>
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
