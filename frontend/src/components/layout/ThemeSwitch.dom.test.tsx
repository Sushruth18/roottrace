// The theme switch: one icon button, light and dark only, remembered between visits.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { ThemeProvider } from '@/components/layout/ThemeProvider'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { createThemeController } from '@/lib/theme'

function setup(stored: string | null = null) {
  const items = new Map<string, string>(stored === null ? [] : [['roottrace-theme', stored]])
  const classes = new Set<string>()
  const root = {
    classList: {
      add: (...n: string[]) => n.forEach((c) => classes.add(c)),
      remove: (...n: string[]) => n.forEach((c) => classes.delete(c)),
    },
    style: { colorScheme: '' },
  }
  const storage = {
    getItem: (k: string) => items.get(k) ?? null,
    setItem: (k: string, v: string) => void items.set(k, v),
  }
  const make = () => createThemeController({ storage, root })
  const view = render(
    <ThemeProvider controller={make()}>
      <ThemeSwitch />
    </ThemeProvider>,
  )
  return { items, classes, root, make, view }
}

describe('ThemeSwitch', () => {
  it('is a single icon button, 32px, quiet at rest, with no System option', () => {
    setup()
    expect(screen.getAllByRole('button')).toHaveLength(1)
    expect(screen.queryByRole('radio')).toBeNull()
    expect(screen.queryByText(/system/i)).toBeNull()
    const button = screen.getByRole('button')
    expect(button.className).toMatch(/\bsize-8\b/)
    expect(button.className).toMatch(/text-ink-muted/)
    expect(button.className).not.toMatch(/(^|\s)bg-(primary|ink|tile-2)\b/)
    expect(button.querySelector('svg')).toBeTruthy()
  })

  it('names the theme it switches to', async () => {
    setup()
    expect(screen.getByRole('button', { name: 'Switch to dark theme' })).toBeTruthy()
    await userEvent.click(screen.getByRole('button'))
    expect(screen.getByRole('button', { name: 'Switch to light theme' })).toBeTruthy()
    await userEvent.click(screen.getByRole('button'))
    expect(screen.getByRole('button', { name: 'Switch to dark theme' })).toBeTruthy()
  })

  it('switches the page theme and remembers it', async () => {
    const { items, classes, root, make, view } = setup()
    await userEvent.click(screen.getByRole('button'))
    expect([...classes]).toEqual(['dark'])
    expect(root.style.colorScheme).toBe('dark')
    expect(items.get('roottrace-theme')).toBe('dark')

    // A later visit starts where this one ended.
    view.unmount()
    render(
      <ThemeProvider controller={make()}>
        <ThemeSwitch />
      </ThemeProvider>,
    )
    expect(screen.getByRole('button', { name: 'Switch to light theme' })).toBeTruthy()

    await userEvent.click(screen.getByRole('button'))
    expect(items.get('roottrace-theme')).toBe('light')
    expect([...classes]).toEqual(['light'])
  })

  it('treats a saved "system" as light', () => {
    const { classes, root } = setup('system')
    expect([...classes]).toEqual(['light'])
    expect(root.style.colorScheme).toBe('light')
    expect(screen.getByRole('button', { name: 'Switch to dark theme' })).toBeTruthy()
  })
})
