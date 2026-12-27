// The landing page: its story and links, the "Approve the fix" button, that each number and each sentence that
// rests on a fact matches the record of INC-0030 or the evaluation report, and the words it must never use.
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Profiler, useLayoutEffect, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import rawReport from '../../../eval/reports/2026-12-26/results.json'
import { Providers } from '@/app/providers'
import { Crack } from '@/components/landing/Crack'
import { INC30 } from '@/landing/inc0030'
import { formatIstDate } from '@/lib/time'
import { LandingPage } from '@/pages/LandingPage'

const renderLanding = (onRender = () => {}) =>
  render(
    <Providers>
      <MemoryRouter>
        <Profiler id="landing" onRender={onRender}>
          <LandingPage />
        </Profiler>
      </MemoryRouter>
    </Providers>,
  )

const text = () => document.body.textContent ?? ''
const ratio = (service: string) => INC30.alerts.find((a) => a.value.service === service && a.value.ratioPercent !== null)!.value.ratioPercent!
const top1 = (system: string) => rawReport.summary.find((s) => s.system === system)!.top1.all
/** Recorded failures with a known cause, each counted once however many tries it got. */
const recordings = new Set(rawReport.runs.filter((r) => r.kind === 'fault' || r.kind === 'coincidental').map((r) => r.run_id)).size
const measuredOn = formatIstDate(rawReport.generated_at)

afterEach(() => {
  vi.restoreAllMocks()
  document.querySelector('meta[name="theme-color"]')?.remove()
  document.documentElement.removeAttribute('style')
  localStorage.clear()
})

describe('structure', () => {
  it('has one h1, then the story in order, with no heading level skipped', () => {
    renderLanding()
    expect(screen.getAllByRole('heading').map((h) => [h.tagName, h.textContent])).toEqual([
      ['H1', 'Everything’s shaking. Follow the crack.'],
      ['H2', 'The front door is shaking.'],
      ['H2', 'Orders is shaking the hardest.'],
      ['H2', 'It started at Payments.'],
      ['H2', 'How do we know?'],
      ['H2', 'You close the crack.'],
      ['H2', 'Does it work?'],
      ['H3', 'What it can’t do yet'],
    ])
  })

  it('has a banner, a main landmark and a footer, and is titled for the tab', () => {
    renderLanding()
    expect(screen.getByRole('banner')).toBeTruthy()
    expect(screen.getByRole('main')).toBeTruthy()
    expect(within(screen.getByRole('contentinfo')).getByText(/Built for Code Red 2026/)).toBeTruthy()
    expect(document.title).toBe('Everything’s shaking. Follow the crack – Hypocenter')
  })

  it('has the app’s theme switch in the header, last, and no other button there', () => {
    renderLanding()
    const header = screen.getByRole('banner')
    const buttons = within(header).getAllByRole('button')
    expect(buttons.map((b) => b.getAttribute('aria-label'))).toEqual(['Switch to dark theme'])
    const link = within(header).getByRole('link', { name: 'Does it work?' })
    expect(link.compareDocumentPosition(buttons[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('hides every drawing from screen readers, and says in words what the shop shows', () => {
    renderLanding()
    const drawings = [...document.querySelectorAll('svg')]
    expect(drawings.length).toBeGreaterThan(5)
    for (const svg of drawings) expect(svg.closest('[aria-hidden="true"]'), svg.outerHTML.slice(0, 80)).toBeTruthy()
    expect(screen.queryByRole('img')).toBeNull()
    expect(text()).toMatch(/online shop, split in two and closed, with 4 alarms going off around it/)
  })

  it('draws one alarm per alert in the incident', () => {
    renderLanding()
    const shop = document.querySelector('.land-hero .land-half-left')!
    expect(shop.querySelectorAll('[data-alarm]')).toHaveLength(INC30.incident.alertCount.value)
  })
})

describe('links', () => {
  it('has a menu of the app’s pages after the logo, and "Does it work?" last', () => {
    renderLanding()
    const header = screen.getByRole('banner')
    expect(within(header).getAllByRole('link').map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
      ['Hypocenter', '/'],
      ['Inbox', '/inbox'],
      ['Evaluation', '/evaluation'],
      ['Audit', '/audit'],
      ['Does it work?', '#results'],
    ])
    const menu = within(header).getByRole('navigation', { name: 'Main' })
    expect(within(menu).getAllByRole('link').map((a) => a.textContent)).toEqual(['Inbox', 'Evaluation', 'Audit'])
  })

  it('goes to the app, to the full evaluation, and down the page', () => {
    renderLanding()
    for (const link of screen.getAllByRole('link', { name: 'Open the app' })) expect(link.getAttribute('href')).toBe('/inbox')
    expect(screen.getByRole('link', { name: /full evaluation, misses included/ }).getAttribute('href')).toBe('/evaluation')
    expect(screen.getByRole('link', { name: 'Hypocenter' }).getAttribute('href')).toBe('/')
    for (const [name, id] of [['Follow it down', 'down'], ['Does it work?', 'results']]) {
      expect(screen.getByRole('link', { name }).getAttribute('href')).toBe(`#${id}`)
      expect(document.getElementById(id)).toBeTruthy()
    }
  })
})

describe('the skip link', () => {
  it('comes first and moves the keyboard to the page body, past the menu', async () => {
    renderLanding()
    await userEvent.tab()
    const skip = screen.getByRole('link', { name: 'Skip to main content' })
    expect(document.activeElement).toBe(skip)
    expect(skip.getAttribute('href')).toBe('#main-content')
    await userEvent.click(skip)
    const main = screen.getByRole('main')
    expect(main.id).toBe('main-content')
    expect(main.getAttribute('tabindex')).toBe('-1') // focusable by the time the browser follows the link
  })
})

describe('the name', () => {
  it('is never machine-translated: "hypocenter" is also a word', () => {
    renderLanding()
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    let seen = 0
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent!.includes('Hypocenter')) continue
      seen++
      expect(node.parentElement!.closest('[translate="no"]'), node.textContent!).toBeTruthy()
      expect(node.textContent).toBe('Hypocenter')
    }
    expect(seen).toBe(4)
  })
})

describe('"Approve the fix"', () => {
  const scene = () => document.querySelector<HTMLElement>('.land-end')!

  it('closes the crack and announces the result, then puts it back', async () => {
    renderLanding()
    const status = screen.getByRole('status')
    expect(scene().dataset.closed).toBe('false')
    expect(status.textContent).toMatch(/^You close the crack\./)

    await userEvent.click(screen.getByRole('button', { name: 'Approve the fix' }))
    expect(scene().dataset.closed).toBe('true')
    // The same element, so a screen reader hears the change.
    expect(screen.getByRole('status')).toBe(status)
    expect(within(status).getByRole('heading', { level: 2 }).textContent).toBe('Solid ground again.')
    expect(status.textContent).toMatch(/The old version is back, the shop passed its health checks/)
    expect(status.textContent).toMatch(/The shop stands straight again and is open\./)

    const again = screen.getByRole('button', { name: 'Break it again' })
    expect(document.activeElement).toBe(again)
    await userEvent.click(again)
    expect(scene().dataset.closed).toBe('false')
    expect(within(status).getByRole('heading', { level: 2 }).textContent).toBe('You close the crack.')
  })

  it('works from the keyboard', async () => {
    renderLanding()
    screen.getByRole('button', { name: 'Approve the fix' }).focus()
    await userEvent.keyboard('{Enter}')
    expect(scene().dataset.closed).toBe('true')
  })

  it('is a plain button, in no form', () => {
    renderLanding()
    const button = screen.getByRole('button', { name: 'Approve the fix' })
    expect(button.getAttribute('type')).toBe('button')
    expect(button.closest('form')).toBeNull()
  })
})

describe('the crack', () => {
  const lit = () => document.querySelector<HTMLElement>('[data-crack-lit]')!
  /** The share still unlit, from the bottom: the one percentage in "inset(0 0 75% 0)", which jsdom shortens. */
  const unlit = () => parseFloat(/^inset\(.*?([\d.]+)%/.exec(lit().style.clipPath)![1])

  function scrolledTo(top: number, pageHeight = 4600) {
    vi.spyOn(document.documentElement, 'scrollHeight', 'get').mockReturnValue(pageHeight)
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({ top, height: 1000 } as DOMRect)
    act(() => void fireEvent.scroll(window))
  }

  it('lights up as far as 62% of the way down the window, and back, without a React render', () => {
    const onRender = vi.fn()
    renderLanding(onRender)
    const renders = onRender.mock.calls.length
    const line = window.innerHeight * 0.62
    for (const [top, hidden] of [[line + 50, 100], [line - 250, 75], [line - 2000, 0], [line - 500, 50]]) {
      scrolledTo(top)
      expect(unlit()).toBeCloseTo(hidden, 5)
    }
    expect(onRender).toHaveBeenCalledTimes(renders)
    expect(lit().getAttribute('style')!.split(';').filter((s) => s.trim())).toHaveLength(1) // clip-path only
  })

  it('is fully lit when the whole page fits in the window', () => {
    renderLanding()
    scrolledTo(5000, window.innerHeight)
    expect(unlit()).toBe(0)
  })

  it('is clipped before the first paint, so it never flashes fully lit', () => {
    let atFirstPaint = ''
    function BeforePaint({ children }: { children: ReactNode }) {
      useLayoutEffect(() => {
        atFirstPaint = lit().style.clipPath
      }, [])
      return children
    }
    render(<BeforePaint><Crack /></BeforePaint>)
    expect(atFirstPaint).toMatch(/^inset\(/)
  })

  it('stops listening when the page closes', () => {
    const remove = vi.spyOn(window, 'removeEventListener')
    renderLanding().unmount()
    expect(remove.mock.calls.map(([type]) => type)).toEqual(expect.arrayContaining(['scroll', 'resize']))
  })
})

describe('the browser bar', () => {
  it('takes the page’s own colour, and the new one when the theme changes', async () => {
    const root = document.documentElement
    root.style.setProperty('--rt-land-floor', 'light floor')
    renderLanding()
    const colour = () => document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')!.content
    expect(colour()).toBe('light floor')
    root.style.setProperty('--rt-land-floor', 'night floor') // as .dark does in index.css
    await userEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }))
    expect(colour()).toBe('night floor')
  })
})

describe('facts', () => {
  it('shows the error rates of the front door and Orders, rounded, and Orders is the highest', () => {
    renderLanding()
    const said = screen.getAllByText(/^Failing/).map((el) => el.textContent)
    expect(said).toEqual([`Failing ${Math.round(ratio('gateway'))}% of the time`, `Failing ${Math.round(ratio('order'))}% of the time`])
    expect(said).toEqual(['Failing 16% of the time', 'Failing 40% of the time'])
    expect(ratio('order')).toBe(Math.max(...INC30.alerts.map((a) => a.value.ratioPercent ?? 0)))
  })

  it('names the recorded cause, and only as the most likely', () => {
    renderLanding()
    expect(INC30.cause.service.value).toBe('payment')
    expect(screen.getByText('Most likely where it started')).toBeTruthy()
    // Orders calls Payments to charge the card, and the charge is what failed.
    expect(INC30.trace.spans.value.map((s) => s.operation)).toEqual(['POST /api/orders', 'POST /orders', 'POST /charge'])
  })

  it('says of each record only what it holds', () => {
    renderLanding()
    const gap = Date.parse(INC30.incident.firstAlertAt.value) - Date.parse(INC30.change.at.value)
    expect(gap).toBeGreaterThan(1000) // "seconds before the first alarm"
    expect(gap).toBeLessThan(60_000)
    expect(screen.getByText('A new error appeared: “rounding error for currency USD”.')).toBeTruthy()
    expect(INC30.log.line.value).toContain('rounding error for currency USD')
    expect(INC30.log.priorWindowCount.value).toBe(0) // "new"
    const { newer, older } = INC30.versionSplit
    expect(screen.getByText(`The new version failed ${Math.round(newer.ratio5xx.value * 100)}% of the time. The old one never did.`)).toBeTruthy()
    expect(older.ratio5xx.value).toBe(0)
  })

  it('tells one round, and never says a person confirmed the cause: nobody reviewed it', async () => {
    const { investigation, cause } = INC30
    expect([investigation.trigger.value, investigation.modelCalls.value]).toEqual(['auto', 1])
    expect(cause.review.value).toBeNull()
    renderLanding()
    const said = text()
    await userEvent.click(screen.getByRole('button', { name: 'Approve the fix' }))
    // What a person did is approve the fix: "a person made the decision".
    expect([said, text()].join('\n')).not.toMatch(/confirm|reviewed|twice|second round/i)
    expect(text()).toContain('a person made the decision')
  })

  it('tells the fix as it was recorded: a trial run, a person’s approval, then a passed check', () => {
    expect(INC30.dryRun.serverSide.value).toBe('passed')
    expect(INC30.approval.decision.value).toBe('approve')
    expect(INC30.verification.outcome.value).toBe('verified')
    expect(INC30.dryRun.lines.value[1]).toContain(INC30.change.fromVersion.value) // "the old version is back"
  })

  it('takes the results from the report, and draws the bars to scale', () => {
    renderLanding()
    const results = document.getElementById('results')!
    expect(results.textContent).toContain(`the cause of ${recordings} recorded failures, ${rawReport.k} times each`)
    expect(top1('RT').total).toBe(recordings * rawReport.k)
    expect(top1('B1').total).toBe(top1('RT').total)
    const rows = [
      ['Hypocenter', top1('RT')],
      ['The same AI, given only the error logs and the alerts', top1('B1')],
    ] as const
    for (const [label, { correct, total }] of rows) {
      expect(within(results).getByText(label).parentElement!.textContent).toBe(`${label} ${correct} of ${total}`)
      const bar = results.querySelector<HTMLElement>(`[data-bar="${label}"]`)!
      expect(parseFloat(bar.style.width)).toBeCloseTo((correct / total) * 100, 3)
    }
  })

  it('describes the baseline and the attempts as the report does', () => {
    renderLanding()
    expect(rawReport.b1_limitation).toMatch(/only the ERROR\/CRITICAL log lines .* plus the alert list/)
    const [ours, theirs] = ['RT', 'B1'].map((s) => rawReport.summary.find((x) => x.system === s)!.models)
    expect(theirs).toEqual(ours) // "the same AI"
    expect([...ours, INC30.cause.model.value].every((m) => m.startsWith('gemini'))).toBe(true)
    expect([rawReport.answers_per_run.RT, rawReport.answers_per_run.B1]).toEqual([rawReport.k, rawReport.k])
    expect(text()).toContain(`with ${rawReport.k} tries at each failure.`)
  })

  it('shows no number that is not in the facts file or the report', () => {
    renderLanding()
    const allowed = new Set([
      '2026', // Code Red 2026, the event's name
      ...[ratio('gateway'), ratio('order'), INC30.versionSplit.newer.ratio5xx.value * 100].map((n) => String(Math.round(n))),
      ...[INC30.incident.alertCount.value, top1('RT').correct, top1('RT').total, top1('B1').correct, recordings, rawReport.k].map(String),
      ...measuredOn.match(/\d+/g)!, // the report's date
    ])
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    const numbers: string[] = []
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      // What an open card shows is checked value by value in Records.dom.test.tsx.
      if (node.parentElement!.closest('.land-record-body')) continue
      numbers.push(...(node.textContent!.match(/\d[\d,.:]*\d|\d/g) ?? []))
    }
    expect(numbers.length).toBeGreaterThan(7)
    for (const n of numbers) expect(allowed.has(n), `"${n}" is not in the facts file or the report`).toBe(true)
  })

  it('every fact carries its source beside it', () => {
    const visit = (node: unknown, path: string) => {
      if (!node || typeof node !== 'object') return
      if ('value' in node) {
        const { source } = node as unknown as { source: { kind: string; id: string; field: string } }
        expect(source, path).toBeTruthy()
        expect(source.id, path).toMatch(/^(E-[MLTKCV]-\d{3}|INC-\d{4}|[0-9a-f-]{36})$/)
        expect(source.field.length, path).toBeGreaterThan(0)
        if (source.kind === 'evidence') expect(source.id, path).toMatch(/^E-[MLTKCV]-\d{3}$/)
        if (source.kind === 'alert') expect(source.id, path).toMatch(/^[0-9a-f-]{36}$/)
        return
      }
      for (const [key, child] of Object.entries(node)) visit(child, `${path}.${key}`)
    }
    visit(INC30, 'INC30')
  })
})

describe('words', () => {
  it('never uses a banned claim or the old name, before or after the button', async () => {
    renderLanding()
    for (const press of [false, true]) {
      if (press) await userEvent.click(screen.getByRole('button', { name: 'Approve the fix' }))
      expect(text()).not.toMatch(/autonomous|self-healing|production-ready|zero hallucinations/i)
      expect([document.title, text()].join('\n')).not.toMatch(/root ?trace|\bRT\b/i)
    }
  })

  it('says plainly that we caused the failures, and what it can’t do', () => {
    renderLanding()
    expect(text()).toMatch(/We broke our own test shop on purpose/)
    expect(text()).toContain(
      'It can carry out two fixes today: going back to an earlier version, or putting a changed setting back.',
    )
    expect(text()).toContain(`These scores were measured on ${measuredOn}, before the latest changes.`)
  })
})
