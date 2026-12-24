import { useLayoutEffect, useRef } from 'react'
import { Outlet, useLocation, useNavigationType } from 'react-router'

/**
 * Around every page: a link to another page opens it at the top, which the router alone does not do. Back and
 * Forward are left to the browser, which restores the place. Not <ScrollRestoration>: it also goes to the top
 * when only the query changes, as when a tab or the evidence drawer opens.
 */
export function RootLayout() {
  const { pathname, hash } = useLocation()
  const type = useNavigationType()
  const shown = useRef(pathname)

  useLayoutEffect(() => {
    if (shown.current === pathname) return
    shown.current = pathname
    if (type === 'PUSH' && !hash) window.scrollTo(0, 0)
  }, [pathname, hash, type])

  return <Outlet />
}
