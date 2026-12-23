// The landing page: its structure, its links, that its results are the Evaluation page's report, that every
// number on it can be traced to the record of INC-0017 or that report, and that the old name is gone.
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import rawReport from '../../../eval/reports/2026-12-10/results.json'
import { ThemeProvider } from '@/components/layout/ThemeProvider'
import { INC17 } from '@/landing/inc0017'
import { createThemeController } from '@/lib/theme'
import { LandingPage } from '@/pages/LandingPage'

function renderLanding() {
  const controller = createThemeController({
    storage: { getItem: () => null, setItem: () => {} },
    root: { classList: { add: () => {}, remove: () => {} }, style: { colorScheme: '' } },
  })
  return render(
    <ThemeProvider controller={controller}>
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    </ThemeProvider>,
  )
}

const text = () => document.body.textContent ?? ''

describe('structure', () => {
  it('has one h1, then the sections in order as h2s', () => {
    renderLanding()
    expect(screen.getAllByRole('heading', { level: 1 }).map((h) => h.textContent)).toEqual(['Find where it started.'])
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'The name',
      'A real run: INC-0017',
      'How it works',
      'Results',
      'What it won’t do',
      'Honest limits',
      'See it for yourself',
    ])
  })

  it('has a banner, a main landmark and a footer that says what it was built for', () => {
    renderLanding()
    expect(screen.getByRole('banner')).toBeTruthy()
    expect(screen.getByRole('main')).toBeTruthy()
    expect(within(screen.getByRole('contentinfo')).getByText(/Built for Code Red 2026/)).toBeTruthy()
  })

  it('is titled for the tab', () => {
    renderLanding()
    expect(document.title).toBe('Find where it started – Hypocenter')
  })

  it('says what it does in the hero', () => {
    renderLanding()
    expect(
      screen.getByText(
        'Hypocenter turns an alert storm into one incident, names the likely cause with evidence you can open, and waits for a person to approve the fix.',
      ),
    ).toBeTruthy()
  })

  it('draws the hero as one labelled picture, with the origin marked payment 1.5.0', () => {
    renderLanding()
    const picture = screen.getByRole('img', { name: /gateway, order and payment/ })
    expect(picture.getAttribute('aria-label')).toMatch(/payment 1\.5\.0/)
    expect(within(picture.closest('figure')!).getByText('payment 1.5.0')).toBeTruthy()
  })

  it('explains the name in two sentences', () => {
    renderLanding()
    const section = screen.getByRole('region', { name: 'The name' })
    const prose = within(section).getByText(/epicenter/)
    expect(prose.textContent).toMatch(/epicenter is where the damage shows/)
    expect(prose.textContent).toMatch(/hypocenter is where it started/)
    expect(prose.textContent!.match(/[.!?](\s|$)/g)).toHaveLength(2)
  })
})

describe('links', () => {
  it('has a header with How it works, Results, the theme switch and Open the app', () => {
    renderLanding()
    const header = screen.getByRole('banner')
    expect(within(header).getByRole('link', { name: 'How it works' }).getAttribute('href')).toBe('#how-it-works')
    expect(within(header).getByRole('link', { name: 'Results' }).getAttribute('href')).toBe('#results')
    expect(within(header).getByRole('button', { name: 'Switch to dark theme' })).toBeTruthy()
    expect(within(header).getByRole('link', { name: 'Open the app' }).getAttribute('href')).toBe('/inbox')
  })

  it('sends "See a real run" to the run', () => {
    renderLanding()
    expect(screen.getByRole('link', { name: 'See a real run' }).getAttribute('href')).toBe('#real-run')
  })

  it('has only real links: every hash has a target, every path is a page of the app', () => {
    renderLanding()
    const links = screen.getAllByRole('link')
    expect(links.length).toBeGreaterThan(0)
    for (const link of links) {
      const href = link.getAttribute('href') ?? ''
      if (href.startsWith('#')) {
        expect(href.length, link.textContent ?? '').toBeGreaterThan(1)
        expect(document.getElementById(href.slice(1)), href).not.toBeNull()
      } else {
        expect(href, link.textContent ?? '').toMatch(/^\/(inbox|evaluation|incidents\/INC-0017(\?ev=E-[MLTKCV]-\d{3})?)?$/)
      }
    }
  })

  it('links each evidence ID it shows to that item in the incident', () => {
    renderLanding()
    const link = screen.getAllByRole('link', { name: 'E-V-001' })[0]
    expect(link.getAttribute('href')).toBe('/incidents/INC-0017?ev=E-V-001')
  })
})

describe('the real run', () => {
  it('leads with the surprise and says plainly that we caused it', () => {
    renderLanding()
    const run = screen.getByRole('region', { name: 'A real run: INC-0017' })
    expect(within(run).getByText('Order had the loudest alert. The fault started in payment.')).toBeTruthy()
    expect(within(run).getByText(/fault we injected into our own test shop/)).toBeTruthy()
  })

  it('tells it in five steps', () => {
    renderLanding()
    const run = screen.getByRole('region', { name: 'A real run: INC-0017' })
    expect(within(run).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
      'The alerts',
      'One incident',
      'The cause',
      'A person approves',
      'Verified recovery',
    ])
  })

  it('shows the 1.4.0 and 1.5.0 error rates from E-V-001', () => {
    renderLanding()
    const table = screen.getByRole('table', { name: /E-V-001/ })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows.map((r) => within(r).getAllByRole('cell').map((c) => c.textContent))).toEqual([
      ['1.4.0', '12,917', '0%'],
      ['1.5.0', '11,310', '60.87%'],
    ])
  })

  it('marks order as the loudest alert', () => {
    renderLanding()
    const loudest = screen.getByText('Loudest').closest('li')!
    expect(loudest.textContent).toMatch(/order/)
    expect(loudest.textContent).toMatch(/46\.84%/)
  })

  it('says who wrote the cause', () => {
    renderLanding()
    expect(screen.getByText(`Written by ${INC17.cause.model.value}`)).toBeTruthy()
  })
})

/** The report's own numbers, worked out here from the raw file, not through the page's helpers. */
function expected() {
  const rt = rawReport.summary.find((s) => s.system === 'RT')!
  const b1 = rawReport.summary.find((s) => s.system === 'B1')!
  const pct = (c: { correct: number; total: number }) => `${Math.round((c.correct / c.total) * 100)}%`
  const runs = new Set(rawReport.runs.filter((r) => r.system === 'RT').map((r) => r.run_id)).size
  return {
    ours: { count: `${rt.top1.all.correct} of ${rt.top1.all.total}`, pct: pct(rt.top1.all) },
    baseline: { count: `${b1.top1.all.correct} of ${b1.top1.all.total}`, pct: pct(b1.top1.all) },
    ourTokens: Math.round(rt.tokens.input!.mean).toLocaleString('en-US'),
    baselineTokens: Math.round(b1.tokens.input!.mean).toLocaleString('en-US'),
    runs,
    model: rt.models[0],
  }
}

describe('results', () => {
  it('match the report the Evaluation page uses', () => {
    renderLanding()
    const e = expected()
    const results = screen.getByRole('region', { name: 'Results' })
    const said = results.textContent ?? ''
    expect(said).toContain(e.ours.pct)
    expect(said).toContain(e.ours.count)
    expect(said).toContain(e.baseline.pct)
    expect(said).toContain(e.baseline.count)
    expect(said).toContain(e.ourTokens)
    expect(said).toContain(e.baselineTokens)
    expect(said).toContain(`${e.runs} runs`)
    expect(said).toContain(e.model)
    expect(said).toMatch(/raw-log baseline/i)
    expect(said).toMatch(/small sample/i)
  })

  it('links to the full Evaluation page, misses included', () => {
    renderLanding()
    const link = within(screen.getByRole('region', { name: 'Results' })).getByRole('link', { name: /misses included/ })
    expect(link.getAttribute('href')).toBe('/evaluation')
  })
})

/** Every digit sequence the facts file and the report hold, with ratios also as percentages. */
function traceable(): string {
  const parts: string[] = [JSON.stringify(INC17), JSON.stringify(rawReport)]
  const walk = (value: unknown) => {
    if (typeof value === 'number') {
      parts.push(String(Math.round(value)), (value * 100).toFixed(2).replace(/\.?0+$/, ''), String(Math.round(value * 100)))
    } else if (value && typeof value === 'object') {
      const { correct, total } = value as { correct?: unknown; total?: unknown }
      if (typeof correct === 'number' && typeof total === 'number' && total > 0) {
        parts.push(String(Math.round((correct / total) * 100)), String(Math.round(100 / total)))
      }
      Object.values(value).forEach(walk)
    }
  }
  walk(INC17)
  walk(rawReport.summary)
  return parts.join('\n')
}

describe('numbers', () => {
  it('are all traceable to the facts file or the report', () => {
    renderLanding()
    const haystack = traceable()
    const derived = new Set(['2026']) // Code Red 2026, the event's name
    // Per text node, so text from two neighbouring elements is never read as one number.
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    const tokens: string[] = []
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      tokens.push(...(node.textContent?.match(/\d[\d,.:]*\d|\d/g) ?? []))
    }
    expect(tokens.length).toBeGreaterThan(20)
    for (const token of tokens) {
      const plain = token.replaceAll(',', '')
      if (derived.has(plain)) continue
      expect(haystack.includes(plain), `"${token}" is not in the facts file or the report`).toBe(true)
    }
  })

  it('every fact carries its source beside it', () => {
    const visit = (node: unknown, path: string) => {
      if (!node || typeof node !== 'object') return
      if ('value' in node) {
        expect((node as { source?: unknown }).source, path).toBeTruthy()
        const source = (node as unknown as { source: { kind: string; id: string; field: string } }).source
        expect(source.id, path).toMatch(/^(E-[MLTKCV]-\d{3}|INC-\d{4}|[0-9a-f-]{36})$/)
        expect(source.field.length, path).toBeGreaterThan(0)
        if (source.kind === 'evidence') expect(source.id, path).toMatch(/^E-[MLTKCV]-\d{3}$/)
        if (source.kind === 'alert') expect(source.id, path).toMatch(/^[0-9a-f-]{36}$/)
        return
      }
      for (const [key, child] of Object.entries(node)) visit(child, `${path}.${key}`)
    }
    visit(INC17, 'INC17')
  })
})

describe('the old name', () => {
  it('appears nowhere on the page, and neither does a bare "RT"', () => {
    renderLanding()
    const named = [...document.querySelectorAll('[aria-label], [title], [alt]')].flatMap((el) =>
      ['aria-label', 'title', 'alt'].map((a) => el.getAttribute(a) ?? ''),
    )
    const all = [document.title, text(), ...named].join('\n')
    expect(all).not.toMatch(/root ?trace/i)
    expect(all).not.toMatch(/\bRT\b/)
  })
})
