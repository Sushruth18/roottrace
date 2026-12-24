import { useCallback, useLayoutEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react'

import { createThemeController, type Theme, type ThemeController } from '@/lib/theme'
import { syncThemeColor } from '@/lib/themeColor'
import { ThemeContext } from '@/lib/useTheme'

/** The real browser APIs. localStorage is read inside each call: touching it can throw when storage is blocked. */
function browserController(): ThemeController {
  return createThemeController({
    storage: {
      getItem: (key) => window.localStorage.getItem(key),
      setItem: (key, value) => window.localStorage.setItem(key, value),
    },
    root: document.documentElement,
  })
}

/**
 * Light or Dark, stored under "roottrace-theme", default light (DESIGN.md, theme setup).
 * index.html has already set the class before the first paint; this keeps it in step afterwards.
 */
export function ThemeProvider({ children, controller: injected }: { children: ReactNode; controller?: ThemeController }) {
  const [controller] = useState(() => injected ?? browserController())
  const theme = useSyncExternalStore(controller.subscribe, controller.getTheme, controller.getTheme)

  const setTheme = useCallback(
    (next: Theme) => {
      // Colours swap in one frame: no transition runs while the classes change.
      const root = typeof document === 'undefined' ? null : document.documentElement
      root?.classList.add('switching')
      controller.setTheme(next)
      if (root) requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove('switching')))
    },
    [controller],
  )

  // After the class has changed, so the token already has the new theme's value. In the app, TopNav then sets
  // the page's own colour; the landing page sets its own too.
  useLayoutEffect(() => syncThemeColor('--rt-sky'), [theme])

  const value = useMemo(() => ({ theme, setTheme }), [theme, setTheme])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}
