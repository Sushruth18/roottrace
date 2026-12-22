import { useCallback, useLayoutEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react'

import { createThemeController, type Theme, type ThemeController } from '@/lib/theme'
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
 * The browser's own chrome (the mobile address bar) takes the header's colour, `--rt-tile`, read from the
 * token so no colour is written here. Created on first use; index.html has none, as it holds no colours.
 */
function syncThemeColor() {
  if (typeof document === 'undefined') return
  const tile = getComputedStyle(document.documentElement).getPropertyValue('--rt-tile').trim()
  if (!tile) return
  let meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
  if (!meta) {
    meta = document.createElement('meta')
    meta.name = 'theme-color'
    document.head.appendChild(meta)
  }
  meta.content = tile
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

  // After the class has changed, so the token already has the new theme's value.
  useLayoutEffect(syncThemeColor, [theme])

  const value = useMemo(() => ({ theme, setTheme }), [theme, setTheme])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}
