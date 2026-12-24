// The product name lives in one constant (lib/brand.ts). Replace it and every visible name follows.
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { PageHeader } from '@/components/layout/PageHeader'
import { ThemeProvider } from '@/components/layout/ThemeProvider'
import { TopNav } from '@/components/layout/TopNav'
import { createThemeController } from '@/lib/theme'

vi.mock('@/lib/brand', () => ({ PRODUCT_NAME: 'Acme Tracer' }))

function shell(children: React.ReactNode) {
  const controller = createThemeController({
    storage: { getItem: () => null, setItem: () => {} },
    root: { classList: { add: () => {}, remove: () => {} }, style: { colorScheme: '' } },
  })
  return (
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider controller={controller}>
        <MemoryRouter>{children}</MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>
  )
}

describe('the product name constant', () => {
  it('is the name in the header', () => {
    render(shell(<TopNav />))
    expect(screen.getByRole('link', { name: 'Acme Tracer' })).toBeTruthy()
    expect(screen.queryByText('Hypocenter')).toBeNull()
  })

  it('is the name in the page title', () => {
    render(shell(<PageHeader title="Inbox" />))
    expect(document.title).toBe('Inbox – Acme Tracer')
  })
})
