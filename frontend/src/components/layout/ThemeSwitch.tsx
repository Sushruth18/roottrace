import { MoonIcon, SunIcon } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useTheme } from '@/lib/useTheme'

/**
 * One icon button, the same 44px quiet button as the user menu beside it. It shows the theme a click
 * switches to (a moon in light, a sun in dark), and its name says so.
 */
export function ThemeSwitch() {
  const { theme, setTheme } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  const Icon = next === 'dark' ? MoonIcon : SunIcon
  return (
    <Button
      variant="band"
      size="icon-street"
      aria-label={`Switch to ${next} theme`}
      onClick={() => setTheme(next)}
    >
      <Icon aria-hidden="true" />
    </Button>
  )
}
