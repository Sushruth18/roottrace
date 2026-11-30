import { Link, NavLink } from 'react-router'

import { ModelBadge } from '@/components/layout/ModelBadge'
import { UserMenu } from '@/components/layout/UserMenu'
import { cn } from '@/lib/utils'

const LINKS = [
  { to: '/', label: 'Inbox', end: true },
  { to: '/evaluation', label: 'Evaluation', end: false },
  { to: '/audit', label: 'Audit', end: false },
]

export function TopNav() {
  return (
    <header className="sticky top-0 z-40 flex h-14 items-center gap-6 border-b bg-surface px-6">
      <Link to="/" className="text-base font-semibold tracking-tight text-foreground">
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
                'rounded-md px-2 py-1 text-sm transition-colors hover:bg-accent hover:text-foreground',
                isActive ? 'bg-accent text-foreground' : 'text-muted-foreground',
              )
            }
          >
            {label}
          </NavLink>
        ))}
      </nav>
      <div className="ml-auto flex items-center gap-4">
        <ModelBadge />
        <UserMenu />
      </div>
    </header>
  )
}
