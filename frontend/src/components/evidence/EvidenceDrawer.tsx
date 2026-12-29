/**
 * The evidence drawer (DESIGN.md): a side panel over the page, below the sticky header. No backdrop and
 * no focus trap, so the answer beside it stays usable. Where it takes the full width (phones) there is
 * nothing beside it, so the page behind it is inert while it is open; the header stays usable.
 * The page renders it outside <main> (a portal), so making <main> inert leaves the drawer alone.
 */

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import {
  AlertTriangleIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ExternalLinkIcon,
  XIcon,
} from 'lucide-react'
import { toast } from 'sonner'

import { EvidenceRaw } from '@/components/evidence/EvidenceRaw'
import { Button } from '@/components/ui/button'
import { useAiTimes } from '@/lib/aiTextTimes'
import { citationsOf, stepEvidence } from '@/lib/evidenceList'
import {
  authorOf,
  checkOf,
  howWeGotIt,
  isRunnable,
  notProvenBy,
  PARTS,
  quoteOf,
  whatItShows,
  WORDS,
  type Rich,
} from '@/lib/explain'
import { parseLogCap } from '@/lib/logCap'
import { DRAWER_ID } from '@/lib/openEvidence'
import { httpUrl } from '@/lib/safeUrl'
import { useEvidenceList } from '@/lib/queries'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatIstDateTime } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { EvidenceItem, HypothesisView, Investigation } from '@/types/api'

/** The drawer is min(480px, 100vw) wide: at this width and below it covers the whole page. */
export const FULL_WIDTH_QUERY = '(max-width: 480px)'

/** While `active` on a screen where the drawer is full width, <main> is inert. */
function usePageInertBehind(active: boolean, drawer: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!active || typeof matchMedia !== 'function') return
    const main = document.getElementById('main-content')
    // Inside <main> the drawer would go inert too; the page portals it out.
    if (!main || (drawer.current && main.contains(drawer.current))) return
    const query = matchMedia(FULL_WIDTH_QUERY)
    const apply = () => {
      if (query.matches) main.setAttribute('inert', '')
      else main.removeAttribute('inert')
    }
    apply()
    query.addEventListener('change', apply)
    return () => {
      query.removeEventListener('change', apply)
      main.removeAttribute('inert')
    }
  }, [active, drawer])
}

/** What the drawer needs of the run the item belongs to. */
type Run = Pick<Investigation, 'model' | 'telemetry' | 'data_gaps'>

interface EvidenceDrawerProps {
  /** Null when closed. */
  evidenceId: string | null
  investigationId: string
  /** Undefined until the investigation has loaded. */
  hypotheses: HypothesisView[] | undefined
  /** The run the item belongs to: its model, time window and data gaps. Without it they are "not recorded". */
  run?: Run | null
  /**
   * The IDs the reader can see, top to bottom (the Signals tab's rows). Previous and next follow it.
   * Without it, or when the open item is not in it, they follow the whole list.
   */
  order?: readonly string[]
  /** Changes each time the drawer opens: focus moves to the heading. A swap does not change it. */
  focusRequest: number
  onStep: (evidenceId: string) => void
  onClose: () => void
}

export function EvidenceDrawer({
  evidenceId,
  investigationId,
  hypotheses,
  run,
  order,
  focusRequest,
  onStep,
  onClose,
}: EvidenceDrawerProps) {
  const titleRef = useRef<HTMLHeadingElement>(null)
  const prevRef = useRef<HTMLButtonElement>(null)
  const nextRef = useRef<HTMLButtonElement>(null)
  const asideRef = useRef<HTMLElement>(null)
  // The whole list, in the API's order: what the drawer steps through unless the page gave it an order.
  const { data: items, isError, isFetching, error } = useEvidenceList(investigationId)

  // The content stays while the panel slides out.
  const [lastId, setLastId] = useState(evidenceId)
  if (evidenceId && evidenceId !== lastId) setLastId(evidenceId)
  const id = evidenceId ?? lastId

  useEffect(() => {
    titleRef.current?.focus({ preventScroll: true })
  }, [focusRequest])

  const isOpen = evidenceId !== null
  usePageInertBehind(isOpen, asideRef)
  useEffect(() => {
    if (!isOpen) return
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      // A dropdown or dialog that used the key to close itself has already prevented it.
      if (event.key !== 'Escape' || event.defaultPrevented) return
      event.preventDefault()
      onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [isOpen, onClose])

  if (!id) return null

  const item = items?.find((candidate) => candidate.id === id)
  // The rows in view when the page gave their order and this item is one of them; the whole list otherwise.
  const sequence: readonly { id: string }[] | undefined = order?.includes(id)
    ? order.map((orderedId) => ({ id: orderedId }))
    : items
  const index = sequence?.findIndex((entry) => entry.id === id) ?? -1

  const step = (by: 1 | -1) => {
    const to = sequence && stepEvidence(sequence, id, by)
    if (!sequence || !to) return
    // The button is about to be disabled, which would drop focus out of the drawer.
    const atEnd = to === sequence[by < 0 ? 0 : sequence.length - 1].id
    if (atEnd && document.activeElement === (by < 0 ? prevRef : nextRef).current) {
      titleRef.current?.focus({ preventScroll: true })
    }
    onStep(to)
  }

  const onArrows = (event: KeyboardEvent) => {
    // A raw-data box that scrolls sideways took the arrow to scroll itself.
    if (event.defaultPrevented) return
    // With a modifier the arrows belong to the browser (Alt+Left is back).
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    step(event.key === 'ArrowLeft' ? -1 : 1)
  }

  return (
    <aside
      ref={asideRef}
      id={DRAWER_ID}
      aria-label="Evidence detail"
      onKeyDown={onArrows}
      className={cn(
        'vt-drawer fixed top-[var(--rt-header-height,3.5rem)] right-0 bottom-0 z-40 w-[min(480px,100vw)] flex-col border-l-[1.5px] border-line-strong bg-paper text-ink shadow-drawer',
        'transition-[translate,display] transition-discrete ease-(--rt-ease-out)',
        isOpen
          ? 'flex translate-x-0 duration-200 starting:translate-x-full'
          : 'hidden translate-x-full duration-[160ms]',
      )}
    >
      <header data-band="layer-3" className="dark flex flex-col gap-3 px-6 pt-4 pb-5">
        <div className="flex items-center gap-2">
          {item && sequence ? (
            <>
              <Button
                ref={prevRef}
                type="button"
                variant="line"
                size="icon-street"
                aria-label="Previous evidence"
                disabled={index === 0}
                onClick={() => step(-1)}
              >
                <ChevronLeftIcon aria-hidden />
              </Button>
              <span className="min-w-18 text-center text-base font-bold">
                {index + 1} of {sequence.length}
              </span>
              <Button
                ref={nextRef}
                type="button"
                variant="line"
                size="icon-street"
                aria-label="Next evidence"
                disabled={index === sequence.length - 1}
                onClick={() => step(1)}
              >
                <ChevronRightIcon aria-hidden />
              </Button>
              <span className="ml-1 text-[14px] text-ink-muted max-sm:hidden">
                Left and right arrows move
              </span>
            </>
          ) : null}
          <Button
            type="button"
            variant="band"
            size="icon-street"
            className="ml-auto"
            aria-label="Close evidence"
            onClick={onClose}
          >
            <XIcon aria-hidden />
          </Button>
        </div>
        <h2
          ref={titleRef}
          tabIndex={-1}
          translate="no"
          data-drawer-title
          className="self-start font-mono text-[22px] leading-tight font-bold wrap-anywhere"
        >
          {id}
        </h2>
        {item ? <Meta item={item} hypotheses={hypotheses} /> : null}
        {/* Stepping keeps focus on the button, so the new item is announced from here. */}
        <p aria-live="polite" className="sr-only">
          {item ? (
            <>
              Showing <span translate="no">{item.id}</span>, {humanize(item.type)},{' '}
              {item.service ? <span translate="no">{item.service}</span> : 'no service'}
            </>
          ) : null}
        </p>
      </header>

      <div className="flex flex-1 flex-col gap-6 overflow-y-auto overscroll-contain px-6 pt-5 pb-10">
        {item ? (
          <Body key={item.id} item={item} hypotheses={hypotheses} run={run} />
        ) : (items && !isFetching) || !investigationId ? (
          <p className="text-[15px] wrap-anywhere">
            <span translate="no">{id}</span> isn't in this investigation
          </p>
        ) : isError ? (
          <p role="alert" className="text-[15px] wrap-anywhere text-critical-text">
            {error instanceof Error ? error.message : 'This evidence could not be loaded.'}
          </p>
        ) : (
          <p className="text-[15px] text-ink-muted">Loading evidence…</p>
        )}
      </div>
    </aside>
  )
}

const BADGES = {
  verified: { label: 'Verified', border: 'border-healthy', Icon: CheckIcon, tint: 'text-healthy' },
  unverified: {
    label: 'Not verified',
    border: 'border-line-strong',
    Icon: AlertTriangleIcon,
    tint: 'text-warning',
  },
  uncited: { label: 'Not cited', border: 'border-line-strong', Icon: null, tint: '' },
}

const BADGE = 'inline-flex h-6 items-center gap-1 rounded-chip border-2 px-2 text-[14px] font-bold'

function Meta({
  item,
  hypotheses,
}: {
  item: EvidenceItem
  hypotheses: HypothesisView[] | undefined
}) {
  const citations = hypotheses && citationsOf(hypotheses, item.id)
  const badge =
    citations &&
    BADGES[
      citations.length === 0
        ? 'uncited'
        : citations.every((c) => c.passed)
          ? 'verified'
          : 'unverified'
    ]
  const start = formatIstDateTime(item.ts_start, '')
  const end = formatIstDateTime(item.ts_end, '')
  const time = start && end && start !== end ? `${start} to ${end}` : start || end || 'not recorded'

  return (
    <dl className="flex flex-wrap items-center gap-x-5 gap-y-2.5 text-base">
      {badge ? (
        <div>
          <dt className="sr-only">Citation check</dt>
          <dd>
            <span data-badge className={cn(BADGE, badge.border)}>
              {badge.Icon ? <badge.Icon className={cn('size-3', badge.tint)} aria-hidden /> : null}
              {badge.label}
            </span>
          </dd>
        </div>
      ) : null}
      {[
        ['Type', capitalize(humanize(item.type))],
        ['Service', item.service ?? 'none'],
        ['Time', time],
      ].map(([label, value]) => (
        <div key={label} className="flex min-w-0 gap-1.5">
          <dt className="text-ink-muted">{label}</dt>
          <dd translate={label === 'Service' ? 'no' : undefined} className="min-w-0 wrap-anywhere">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-2.5 border-t-3 border-current pt-3.5 first:border-t-0 first:pt-0">
      <h3 className="type-street-part">{title}</h3>
      {children}
    </section>
  )
}

/** Names from telemetry inside a sentence are not translated. */
function Words({ rich }: { rich: Rich }) {
  return rich.map((part, i) =>
    typeof part === 'string' ? (
      part
    ) : (
      <span key={i} translate="no">
        {part.raw}
      </span>
    ),
  )
}

async function copyQuery(query: string) {
  try {
    await navigator.clipboard.writeText(query)
    toast.success(WORDS.copied)
  } catch {
    toast.error(WORDS.copyFailed)
  }
}

function Body({
  item,
  hypotheses,
  run,
}: {
  item: EvidenceItem
  hypotheses: HypothesisView[] | undefined
  run: Run | null | undefined
}) {
  const citations = hypotheses && citationsOf(hypotheses, item.id)
  const cap = parseLogCap(run?.data_gaps)
  const quote = quoteOf(item)
  const how = howWeGotIt(item, run?.telemetry, cap)

  return (
    <>
      <Part title={PARTS.shows}>
        <p className="text-[24px] leading-snug font-semibold tracking-[-0.01em] wrap-anywhere">
          <Words rich={whatItShows(item, cap)} />
        </p>
        {quote ? (
          <p translate="no" className="line-clamp-2 border-l-3 border-line-strong pl-3 font-mono text-[14px] wrap-anywhere">
            {quote}
          </p>
        ) : null}
      </Part>

      {citations ? (
        <Part title={PARTS.why}>
          <Claims citations={citations} type={item.type} model={run?.model} />
        </Part>
      ) : null}

      <Part title={PARTS.how}>
        <dl className="flex flex-col gap-2.5 text-base">
          {(['source', 'window', 'steps'] as const).map((key) => (
            <div key={key}>
              <dt className="text-[14px] font-bold text-ink-muted">{WORDS[key]}</dt>
              <dd className="wrap-anywhere">{how[key]}</dd>
            </div>
          ))}
        </dl>
      </Part>

      {citations ? (
        <Part title={PARTS.check}>
          <Checks citations={citations} />
        </Part>
      ) : null}

      <Part title={PARTS.limits}>
        <p className="text-base">{notProvenBy(item)}</p>
      </Part>

      <RawData item={item} />
    </>
  )
}

type Citations = ReturnType<typeof citationsOf>

function Claims({
  citations,
  type,
  model,
}: {
  citations: Citations
  type: EvidenceItem['type']
  model: string | null | undefined
}) {
  const aiTimes = useAiTimes()
  if (citations.length === 0) return <p className="text-base">{WORDS.notCited}</p>
  return (
    <ul className="flex flex-col divide-y divide-line">
      {citations.map((citation, i) => (
        <li key={i} className="flex flex-col gap-1.5 py-3 first:pt-0 last:pb-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-base">
            {citation.contradicts ? (
              <span className="inline-flex h-6 items-center gap-1 rounded-chip bg-critical-tint px-2 text-[14px] font-bold text-critical-text">
                <XIcon className="size-3 text-critical" aria-hidden />
                {WORDS.against}
              </span>
            ) : (
              <span className="inline-flex h-6 items-center rounded-chip border-[1.5px] border-line-strong px-2 text-[14px] font-bold">
                {WORDS.supports}
              </span>
            )}
            <span>
              {citation.rank === 1 ? WORDS.mainDiagnosis : WORDS.otherCause}:{' '}
              <b>
                Hypothesis {citation.rank}, <span translate="no">{citation.service}</span>
              </b>
            </span>
          </div>
          <p className="text-base wrap-anywhere">{citation.claim ? aiTimes(citation.claim) : WORDS.noClaim}</p>
          <p className="text-[14px] text-ink-muted wrap-anywhere">{authorOf(citation.contradicts, type, model)}</p>
        </li>
      ))}
    </ul>
  )
}

/** One result when every citation got the same one, else a result for each hypothesis. */
function Checks({ citations }: { citations: Citations }) {
  const checks = citations.length ? citations.map(checkOf) : [checkOf(null)]
  const same = checks.every((check) => check.text === checks[0].text)
  return (
    <ul className="flex flex-col gap-3 text-base">
      {(same ? checks.slice(0, 1) : checks).map((check, i) => (
        <li key={i}>
          <b className="block">
            {same ? null : <>Hypothesis {citations[i].rank}: </>}
            {check.label}
          </b>
          {check.text}
        </li>
      ))}
    </ul>
  )
}

/** Closed at first, for every item: the values as stored, the query and the source. */
function RawData({ item }: { item: EvidenceItem }) {
  const runnable = isRunnable(item)
  return (
    <details className="group min-w-0 border-t-3 border-current pt-3.5">
      <summary className="flex cursor-pointer list-none items-center gap-2 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="size-5 shrink-0 group-open:rotate-90" aria-hidden />
        <h3 className="type-street-part">{PARTS.raw}</h3>
      </summary>
      <div className="flex min-w-0 flex-col gap-3 pt-3.5">
        <p className="text-[14px] text-ink-muted">{WORDS.originals}</p>
        <p className="text-base font-bold">{WORDS.values}</p>
        <EvidenceRaw type={item.type} summary={item.summary} start={item.ts_start} end={item.ts_end} />
        <div className="mt-3 flex items-center justify-between gap-2">
          <p className="text-base font-bold">{runnable ? WORDS.query : WORDS.lookup}</p>
          {item.query ? (
            <Button type="button" variant="line" size="sm" onClick={() => copyQuery(item.query)}>
              {runnable ? WORDS.copy : WORDS.copyLookup}
            </Button>
          ) : null}
        </div>
        {item.query ? (
          <pre translate="no" className="rounded-control bg-diff-bg px-3 py-2.5 font-mono text-[13px] whitespace-pre-wrap wrap-anywhere">
            {item.query}
          </pre>
        ) : (
          <p className="text-[15px] text-ink-muted">{WORDS.noQuery}</p>
        )}
        {item.source_url ? (
          <>
            <p className="mt-3 text-base font-bold">{WORDS.source}</p>
            <SourceLink url={item.source_url} />
          </>
        ) : null}
      </div>
    </details>
  )
}

/** A link for an http(s) URL; anything else (javascript:, data:, a relative path) stays plain text. */
function SourceLink({ url }: { url: string }) {
  const href = httpUrl(url)
  if (!href) {
    return (
      <p translate="no" className="font-mono text-[13px] wrap-anywhere">
        {url}
      </p>
    )
  }
  return (
    <p className="text-sm wrap-anywhere">
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="rounded-chip text-link underline underline-offset-3 transition-[background-color] duration-[120ms] hover:bg-link-tint"
      >
        {url}
        <ExternalLinkIcon className="ml-1 inline size-3" aria-hidden />
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
    </p>
  )
}
