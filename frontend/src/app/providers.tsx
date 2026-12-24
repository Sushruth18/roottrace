import type { ReactNode } from 'react'

import { ThemeProvider } from '@/components/layout/ThemeProvider'

/**
 * What every page needs, the landing page included: the theme. The app's own providers (data cache, tooltips,
 * toasts) live in AppProviders, inside the app's lazy chunk, so the landing page never loads them.
 */
export function Providers({ children }: { children: ReactNode }) {
  return <ThemeProvider>{children}</ThemeProvider>
}
