import { Outlet } from 'react-router'

import { TopNav } from '@/components/layout/TopNav'

export function AppShell() {
  return (
    <div className="flex min-h-svh flex-col">
      <TopNav />
      <main id="main-content" className="flex flex-1 flex-col px-6 py-8">
        <Outlet />
      </main>
    </div>
  )
}
