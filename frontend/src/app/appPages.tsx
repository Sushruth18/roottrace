/**
 * The app, as one lazy chunk: its layout (providers and shell) and the pages that load with it. The router
 * imports this module only for an app route, so the landing page at / loads none of it. Evaluation and Audit
 * stay chunks of their own.
 */
import { AppProviders } from '@/app/AppProviders'
import { AppShell } from '@/components/layout/AppShell'

export { InboxPage } from '@/pages/InboxPage'
export { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
export { NotFoundPage } from '@/pages/NotFoundPage'

export function AppLayout() {
  return (
    <AppProviders>
      <AppShell />
    </AppProviders>
  )
}
