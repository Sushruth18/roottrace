import { useCallback, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react'

import { createThemeController, type Theme, type ThemeController } from '@/lib/theme'
import { ThemeContext } from '@/lib/useTheme'

/** The real browser APIs. localStorage is read inside each call: touching it can throw when storage is blocked. */
function browserController(): ThemeController {
  return createThemeController({
    storage: {
      getItem: (key) => window.localStorage.getItem(key),
      setItem: (key, value) => window.localStorage.setItem(key, value),
    },
    darkQuery: window.matchMedia('(prefers-color-scheme: dark)'),
    root: document.documentElement,
  })
}

/**
 * Light, Dark or System, stored under "roottrace-theme", default light (DESIGN.md, theme setup).
 * index.html has already set the class before the first paint; this keeps it in step afterwards.
 */
export function ThemeProvider({ children, controller: injected }: { children: ReactNode; controller?: ThemeController }) {
  const [controller] = useState(() => injected ?? browserController())
  const theme = useSyncExternalStore(controller.subscribe, controller.getTheme, controller.getTheme)
  const resolvedTheme = useSyncExternalStore(controller.subscribe, controller.getResolvedTheme, controller.getResolvedTheme)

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

  const value = useMemo(() => ({ theme, resolvedTheme, setTheme }), [theme, resolvedTheme, setTheme])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}
