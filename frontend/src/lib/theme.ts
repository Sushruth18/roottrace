/**
 * Theme state: Light or Dark, stored under "roottrace-theme", default light.
 * The pre-paint script in index.html makes the same first decision; keep them in step.
 * A "system" value saved by an older version is not a theme any more and loads as light.
 */
export type Theme = 'light' | 'dark'

export const STORAGE_KEY = 'roottrace-theme'
export const DEFAULT_THEME: Theme = 'light'

type ThemeRoot = {
  classList: { add(...names: string[]): void; remove(...names: string[]): void }
  style: { colorScheme: string }
}

export type ThemeControllerDeps = {
  storage: Pick<Storage, 'getItem' | 'setItem'>
  root: ThemeRoot
}

const isTheme = (value: unknown): value is Theme => value === 'light' || value === 'dark'

export function createThemeController({ storage, root }: ThemeControllerDeps) {
  let stored: string | null = null
  try {
    stored = storage.getItem(STORAGE_KEY)
  } catch {
    // Storage blocked (privacy settings): fall back to the default.
  }
  let theme: Theme = isTheme(stored) ? stored : DEFAULT_THEME

  function apply() {
    root.classList.remove('light', 'dark')
    root.classList.add(theme)
    root.style.colorScheme = theme
  }
  apply()

  const listeners = new Set<() => void>()

  return {
    getTheme: () => theme,
    setTheme(next: Theme) {
      theme = next
      try {
        storage.setItem(STORAGE_KEY, next)
      } catch {
        // Storage blocked: the choice lasts for this page only.
      }
      apply()
      listeners.forEach((fn) => fn())
    },
    subscribe(fn: () => void) {
      listeners.add(fn)
      return () => void listeners.delete(fn)
    },
  }
}

export type ThemeController = ReturnType<typeof createThemeController>
