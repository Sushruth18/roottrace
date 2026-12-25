import { Outlet, useLocation } from 'react-router'

import { TopNav } from '@/components/layout/TopNav'
import { pageBand } from '@/lib/pageBand'
import { cn } from '@/lib/utils'
import '@/components/street/street.css'

export function AppShell() {
  const { rebuilt } = pageBand(useLocation().pathname)
  return (
    <div className="flex min-h-svh flex-col">
      <TopNav />
      {/* A rebuilt page draws its own bands, edge to edge. */}
      <main id="main-content" className={cn('flex flex-1 flex-col', !rebuilt && 'px-6 py-8')}>
        <Outlet />
      </main>
    </div>
  )
}
