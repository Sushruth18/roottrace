import { createBrowserRouter, matchRoutes, type RouteObject } from 'react-router'

import { AppShell } from '@/components/layout/AppShell'
import { InboxPage } from '@/pages/InboxPage'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import { NotFoundPage } from '@/pages/NotFoundPage'

/**
 * Evaluation and Audit load on first use, in chunks of their own. The router loads a lazy route before it
 * shows it, so the page you leave stays on screen until the next one is ready: no empty frame in between.
 */
export const routes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <InboxPage /> },
      // Tab lives in the URL: /incidents/:id?tab=diagnosis|signals|timeline|actions
      { path: 'incidents/:id', element: <IncidentWorkspacePage /> },
      {
        path: 'evaluation',
        lazy: async () => ({ Component: (await import('@/pages/EvaluationPage')).EvaluationPage }),
      },
      { path: 'audit', lazy: async () => ({ Component: (await import('@/pages/AuditPage')).AuditPage }) },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

/**
 * The router, with any lazy route the first URL needs already loaded (React Router's documented pattern),
 * so the first paint has the shell and its page together.
 */
export async function createAppRouter() {
  const lazyMatches = matchRoutes(routes, window.location)?.filter((m) => typeof m.route.lazy === 'function') ?? []
  await Promise.all(
    lazyMatches.map(async ({ route }) => {
      const load = route.lazy as () => Promise<Partial<RouteObject>>
      Object.assign(route, { ...(await load()), lazy: undefined })
    }),
  )
  return createBrowserRouter(routes)
}
