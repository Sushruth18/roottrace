import { createContext, useContext } from 'react'

import type { Theme } from '@/lib/theme'

export type ThemeState = {
  /** What is on screen: light or dark. */
  theme: Theme
  setTheme: (theme: Theme) => void
}

export const ThemeContext = createContext<ThemeState | undefined>(undefined)

export function useTheme(): ThemeState {
  const state = useContext(ThemeContext)
  if (!state) throw new Error('useTheme must be used within a ThemeProvider')
  return state
}
