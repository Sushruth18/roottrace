import { createBrowserRouter, matchRoutes, redirect, type RouteObject } from 'react-router'

import { RootLayout } from '@/app/RootLayout'

/** The app chunk (layout and its main pages): loaded only for an app route, never for the landing page. */
const app = () => import('@/app/appPages')

/**
 * Every route is lazy, so the landing page at / and the app under it load separately: opening / loads
 * neither the app's shell, its data layer nor its mocks. The router loads a lazy route before it shows it,
 * so the page you leave stays on screen until the next one is ready: no empty frame in between.
 */
export const routes: RouteObject[] = [
  {
    Component: RootLayout,
    children: [
      {
        index: true,
        lazy: async () => ({ Component: (await import('@/pages/LandingPage')).LandingPage }),
      },
      // A list of incidents is the Inbox: an address someone might type.
      // HydrateFallback: nothing shows while the redirect runs on a first visit.
      { path: 'incidents', loader: () => redirect('/inbox'), HydrateFallback: () => null },
      {
        lazy: async () => ({ Component: (await app()).AppLayout }),
        children: [
          { path: 'inbox', lazy: async () => ({ Component: (await app()).InboxPage }) },
          // Tab lives in the URL: /incidents/:id?tab=diagnosis|signals|timeline|actions
          { path: 'incidents/:id', lazy: async () => ({ Component: (await app()).IncidentWorkspacePage }) },
          {
            path: 'evaluation',
            lazy: async () => ({ Component: (await import('@/pages/EvaluationPage')).EvaluationPage }),
          },
          { path: 'audit', lazy: async () => ({ Component: (await import('@/pages/AuditPage')).AuditPage }) },
          { path: '*', lazy: async () => ({ Component: (await app()).NotFoundPage }) },
        ],
      },
    ],
  },
]

/**
 * Loads the lazy routes `location` matches and puts what they load in their place (React Router's documented
 * pattern), so a router created after it shows that page on its first render, with no empty frame.
 */
export async function loadRoutesFor(location: Parameters<typeof matchRoutes>[1]) {
  const lazyMatches = matchRoutes(routes, location)?.filter((m) => typeof m.route.lazy === 'function') ?? []
  await Promise.all(
    lazyMatches.map(async ({ route }) => {
      const load = route.lazy as () => Promise<Partial<RouteObject>>
      Object.assign(route, { ...(await load()), lazy: undefined })
    }),
  )
}

/** The router, with the routes the first URL needs already loaded, so the first paint has the shell and its page together. */
export async function createAppRouter() {
  await loadRoutesFor(window.location)
  return createBrowserRouter(routes)
}
