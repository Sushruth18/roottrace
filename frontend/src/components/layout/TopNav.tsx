import { Link, NavLink, useMatch } from 'react-router'

import { Logo } from '@/components/layout/Logo'
import { ModelBadge } from '@/components/layout/ModelBadge'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { UserMenu } from '@/components/layout/UserMenu'
import { PRODUCT_NAME } from '@/lib/brand'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { useIncident, useInvestigation } from '@/lib/queries'
import { cn } from '@/lib/utils'

const LINKS = [
  { to: '/', label: 'Inbox', end: true },
  { to: '/evaluation', label: 'Evaluation', end: false },
  { to: '/audit', label: 'Audit', end: false },
]

/**
 * Model of the current incident's latest investigation, from its last LLM call.
 * Same query keys as the incident page, so this reads its cache rather than refetching.
 */
function useCurrentModel(): string | null {
  const incidentId = useMatch('/incidents/:id')?.params.id ?? ''
  const incident = useIncident(incidentId)
  const investigation = useInvestigation(incident.data?.latest_investigation?.id ?? '')
  const calls = investigation.data?.llm_calls ?? []
  return calls.length > 0 ? calls[calls.length - 1].model : null
}

/** Tells CSS how tall the sticky header is (it wraps on phones), so focused content scrolls clear of it. */
function publishHeaderHeight(header: HTMLElement) {
  const observer = new ResizeObserver(() => {
    document.documentElement.style.setProperty('--rt-header-height', `${header.offsetHeight}px`)
  })
  observer.observe(header)
  return () => observer.disconnect()
}

export function TopNav() {
  const model = useCurrentModel()
  return (
    <header
      ref={publishHeaderHeight}
      className="sticky top-0 z-40 flex h-14 items-center gap-6 border-b bg-tile px-6 max-md:h-auto max-md:flex-wrap max-md:gap-y-2 max-md:py-2"
    >
      <a
        href="#main-content"
        // Runs before the browser follows the hash, so the target is focusable by then.
        onClick={() => {
          const main = document.getElementById('main-content')
          if (main) focusableUntilBlur(main)
        }}
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-control focus:bg-tile focus:px-3 focus:py-2 focus:text-sm focus:font-bold focus:text-foreground"
      >
        Skip to main content
      </a>
      <Link
        to="/"
        translate="no"
        className="group flex items-center gap-2 text-base font-bold text-foreground underline-offset-4"
      >
        {/* Optical centring: down half a pixel, so the mark overhangs the name's cap height and baseline equally. */}
        <Logo className="translate-y-[0.5px]" />
        <span className="group-hover:underline">{PRODUCT_NAME}</span>
      </Link>
      <nav aria-label="Main" className="flex items-center gap-2">
        {LINKS.map(({ to, label, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cn(
                'rounded-control px-2.5 py-1.5 text-[15px] hover:bg-tile-2 hover:text-foreground',
                isActive ? 'bg-tile-2 font-bold text-foreground' : 'text-muted-foreground',
              )
            }
          >
            {label}
          </NavLink>
        ))}
      </nav>
      <div className="ml-auto flex items-center gap-4">
        <ModelBadge model={model} />
        <ThemeSwitch />
        <UserMenu />
      </div>
    </header>
  )
}
