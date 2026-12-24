import { useEffect } from 'react'
import { Link, NavLink, useLocation, useMatch } from 'react-router'

import { Logo } from '@/components/layout/Logo'
import { ModelBadge } from '@/components/layout/ModelBadge'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { UserMenu } from '@/components/layout/UserMenu'
import { Band } from '@/components/street/Band'
import { PRODUCT_NAME } from '@/lib/brand'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { publishHeaderHeight } from '@/lib/headerHeight'
import { pageBand } from '@/lib/pageBand'
import { useIncident, useInvestigation } from '@/lib/queries'
import { syncThemeColor } from '@/lib/themeColor'
import { useTheme } from '@/lib/useTheme'
import { cn } from '@/lib/utils'

const LINKS = [
  { to: '/inbox', label: 'Inbox', end: true },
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

/**
 * The header is the top of the page's own band: the same colour, no line of its own. A page not rebuilt yet has
 * no band under it, so there the header ends on the ground line.
 */
export function TopNav() {
  const model = useCurrentModel()
  const { tone, rebuilt } = pageBand(useLocation().pathname)
  const { theme } = useTheme()

  // An effect, not a layout effect: the landing page puts its own colour back in one when it is left.
  useEffect(() => syncThemeColor(`--rt-${tone}`), [tone, theme])

  return (
    <Band as="header" ref={publishHeaderHeight} tone={tone} ground={!rebuilt} className="sticky top-0 z-40">
      <div
        className={cn(
          'flex items-center gap-x-9 gap-y-1 py-4 max-md:flex-wrap max-md:gap-x-4 max-md:pt-3 max-md:pb-2',
          rebuilt ? 'street-column' : 'px-6',
        )}
      >
        <a
          href="#main-content"
          // Runs before the browser follows the hash, so the target is focusable by then.
          onClick={() => {
            const main = document.getElementById('main-content')
            if (main) focusableUntilBlur(main)
          }}
          className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-chip focus:bg-solid focus:px-3 focus:py-2 focus:text-sm focus:font-bold focus:text-on-solid"
        >
          Skip to main content
        </a>
        <Link
          to="/"
          translate="no"
          className="group flex items-center gap-2.5 text-[20px] font-bold underline-offset-4"
        >
          {/* Optical centring: down half a pixel, so the mark overhangs the name's cap height and baseline equally. */}
          <Logo className="size-7 translate-y-[0.5px]" />
          <span className="group-hover:underline">{PRODUCT_NAME}</span>
        </Link>
        <nav aria-label="Main" className="flex items-center gap-x-6.5 max-md:order-3 max-md:w-full">
          {LINKS.map(({ to, label, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  'border-b-4 border-transparent pt-2.5 pb-1.5 text-[17px] hover:border-current/40',
                  isActive ? 'border-current font-extrabold hover:border-current' : 'font-semibold',
                )
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2 max-sm:contents">
          <ModelBadge model={model} />
          <div className="flex items-center gap-2 max-sm:order-1 max-sm:ml-auto">
            <ThemeSwitch />
            <UserMenu />
          </div>
        </div>
      </div>
    </Band>
  )
}
