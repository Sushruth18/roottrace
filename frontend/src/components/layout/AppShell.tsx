import { Outlet } from 'react-router'

import { TopNav } from '@/components/layout/TopNav'

export function AppShell() {
  return (
    <div className="flex min-h-svh flex-col">
      <TopNav />
      <main className="flex flex-1 flex-col px-6 py-6">
        <Outlet />
      </main>
    </div>
  )
}
