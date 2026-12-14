import { Link, NavLink, useMatch } from 'react-router'

import { ModelBadge } from '@/components/layout/ModelBadge'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { UserMenu } from '@/components/layout/UserMenu'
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

export function TopNav() {
  const model = useCurrentModel()
  return (
    <header className="sticky top-0 z-40 flex h-14 items-center gap-6 border-b bg-panel px-6">
      <Link to="/" className="text-base font-bold text-foreground">
        RootTrace
      </Link>
      <nav aria-label="Main" className="flex items-center gap-2">
        {LINKS.map(({ to, label, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              cn(
                'rounded-sm px-2 py-1 text-sm hover:bg-ground hover:text-foreground',
                isActive ? 'bg-ground text-foreground' : 'text-muted-foreground',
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
