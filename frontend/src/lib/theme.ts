/**
 * Theme state: Light, Dark or System, stored under "roottrace-theme", default light.
 * The pre-paint script in index.html makes the same first decision; keep them in step.
 */
export type Theme = 'light' | 'dark' | 'system'
export type ResolvedTheme = 'light' | 'dark'

export const STORAGE_KEY = 'roottrace-theme'
export const DEFAULT_THEME: Theme = 'light'

type ThemeRoot = {
  classList: { add(...names: string[]): void; remove(...names: string[]): void }
  style: { colorScheme: string }
}

export type ThemeControllerDeps = {
  storage: Pick<Storage, 'getItem' | 'setItem'>
  darkQuery: Pick<MediaQueryList, 'matches' | 'addEventListener' | 'removeEventListener'>
  root: ThemeRoot
}

const isTheme = (value: unknown): value is Theme => value === 'light' || value === 'dark' || value === 'system'

export function createThemeController({ storage, darkQuery, root }: ThemeControllerDeps) {
  let stored: string | null = null
  try {
    stored = storage.getItem(STORAGE_KEY)
  } catch {
    // Storage blocked (privacy settings): fall back to the default.
  }
  let theme: Theme = isTheme(stored) ? stored : DEFAULT_THEME

  const resolve = (): ResolvedTheme => (theme === 'system' ? (darkQuery.matches ? 'dark' : 'light') : theme)

  function apply() {
    const resolved = resolve()
    root.classList.remove('light', 'dark')
    root.classList.add(resolved)
    root.style.colorScheme = resolved
  }
  apply()

  const listeners = new Set<() => void>()
  const notify = () => listeners.forEach((fn) => fn())

  const onSystemChange = () => {
    if (theme !== 'system') return
    apply()
    notify()
  }

  return {
    getTheme: () => theme,
    getResolvedTheme: resolve,
    setTheme(next: Theme) {
      theme = next
      try {
        storage.setItem(STORAGE_KEY, next)
      } catch {
        // Storage blocked: the choice lasts for this page only.
      }
      apply()
      notify()
    },
    /**
     * The OS listener lives only while someone is subscribed. A controller React throws away
     * (StrictMode runs the initializer twice) is never subscribed, so it can never touch the page.
     */
    subscribe(fn: () => void) {
      if (listeners.size === 0) {
        darkQuery.addEventListener('change', onSystemChange)
        if (theme === 'system') apply() // the OS may have switched while nothing was listening
      }
      listeners.add(fn)
      return () => {
        listeners.delete(fn)
        if (listeners.size === 0) darkQuery.removeEventListener('change', onSystemChange)
      }
    },
  }
}

export type ThemeController = ReturnType<typeof createThemeController>
