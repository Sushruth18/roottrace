import { createContext, useContext } from 'react'

import type { ResolvedTheme, Theme } from '@/lib/theme'

export type ThemeState = {
  /** What the person chose: light, dark or system. */
  theme: Theme
  /** What is on screen now: system resolved through prefers-color-scheme. */
  resolvedTheme: ResolvedTheme
  setTheme: (theme: Theme) => void
}

export const ThemeContext = createContext<ThemeState | undefined>(undefined)

export function useTheme(): ThemeState {
  const state = useContext(ThemeContext)
  if (!state) throw new Error('useTheme must be used within a ThemeProvider')
  return state
}
