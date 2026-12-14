import { Monitor, Moon, Sun, type LucideIcon } from 'lucide-react'

import type { Theme } from '@/lib/theme'
import { useTheme } from '@/lib/useTheme'

const OPTIONS: { value: Theme; label: string; Icon: LucideIcon }[] = [
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
  { value: 'system', label: 'System', Icon: Monitor },
]

/** Light, Dark or System. Native radios, so arrow keys and screen readers work without extra code. */
export function ThemeSwitch() {
  const { theme, setTheme } = useTheme()
  return (
    <fieldset className="flex gap-0.5 rounded-[11px] border border-line p-[3px]">
      <legend className="sr-only">Theme</legend>
      {OPTIONS.map(({ value, label, Icon }) => (
        <label
          key={value}
          className="flex h-8 cursor-pointer items-center gap-1.5 rounded-control px-2.5 text-sm font-bold text-ink-muted hover:text-ink has-checked:bg-ink has-checked:text-tile has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-link"
        >
          <input
            type="radio"
            name="roottrace-theme"
            value={value}
            checked={theme === value}
            onChange={() => setTheme(value)}
            className="sr-only"
          />
          <Icon aria-hidden="true" className="size-3.5" />
          {/* Icons only below 768px; the text stays as the radio's accessible name. */}
          <span className="max-md:sr-only">{label}</span>
        </label>
      ))}
    </fieldset>
  )
}
