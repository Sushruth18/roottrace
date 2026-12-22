// The evidence item's source link: a link only for http: and https:, plain text for anything else.
import { render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import { EvidenceDrawer } from '@/components/evidence/EvidenceDrawer'
import { queryKeys } from '@/lib/queries'
import { liveEvidence } from '@/test/liveEvidence'
import type { EvidenceItem } from '@/types/api'

const INV = 'inv-src'

function show(sourceUrl: string | null) {
  const item = { ...(liveEvidence[0] as unknown as EvidenceItem), source_url: sourceUrl }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(queryKeys.evidenceList(INV), [item])
  render(
    <QueryClientProvider client={client}>
      <EvidenceDrawer
        evidenceId={item.id}
        investigationId={INV}
        hypotheses={[]}
        focusRequest={0}
        onStep={() => {}}
        onClose={() => {}}
      />
    </QueryClientProvider>,
  )
  return screen.getByRole('complementary', { name: 'Evidence detail' })
}

describe('evidence source link', () => {
  it.each(['https://grafana.example/d/abc?var=1', 'http://localhost:16686/trace/1f2e'])('links %s', (url) => {
    const drawer = show(url)
    const link = within(drawer).getByRole('link', { name: new RegExp(url.replace(/[?./]/g, '\\$&')) })
    expect(link.getAttribute('href')).toBe(url)
  })

  it.each([
    'javascript:alert(document.cookie)',
    'JavaScript:alert(1)',
    ' javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    'file:///etc/passwd',
    '/relative/path',
    'not a url',
  ])('shows %s as plain text, never as a link', (url) => {
    const drawer = show(url)
    expect(within(drawer).queryByRole('link')).toBeNull()
    expect(drawer.querySelector('a[href]')).toBeNull()
    expect(within(drawer).getByText(url.trim())).toBeTruthy()
  })
})
