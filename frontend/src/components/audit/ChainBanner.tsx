import type { Ref } from 'react'
import { Link, useLocation } from 'react-router'

import { Band, StreetColumn } from '@/components/street/Band'
import { Button } from '@/components/ui/button'
import { withEntryParam, type ChainState } from '@/lib/auditView'
import { formatIstDateTime } from '@/lib/time'

/**
 * The top of the page: the result of the check of the whole log, as its heading. The check never reads the
 * filters, and one that did not finish is never written as a result. It finds entries that were edited; it cannot
 * notice that the newest ones were deleted, and says so.
 */
export function ChainBanner({
  chain,
  lastAt,
  onCheck,
  headingRef,
}: {
  chain: ChainState
  lastAt: number
  onCheck: () => void
  headingRef?: Ref<HTMLHeadingElement>
}) {
  const location = useLocation()
  const checking = chain.kind === 'checking'
  const failed = chain.kind === 'failed'
  const lastChecked = !checking && lastAt > 0 ? formatIstDateTime(new Date(lastAt).toISOString()) : null
  const brokenAt = chain.kind === 'broken' ? chain.at : null
  const { headline, detail } = describe(chain)

  return (
    <Band as="section" tone="layer-3" ground aria-label="Audit chain">
      <StreetColumn className="dark pt-6.5 pb-13.5 max-[901px]:pb-10">
        <div className="grid items-end gap-x-10 gap-y-5.5 min-[901px]:grid-cols-[minmax(0,1fr)_auto]">
          <div className="flex min-w-0 flex-col items-start gap-4">
            <div role={failed || chain.kind === 'broken' ? 'alert' : 'status'} className="flex flex-col gap-4">
              <h1 ref={headingRef} className="type-street-title text-balance">{headline}</h1>
              <p className="max-w-[32em] text-[20px] leading-normal text-pretty max-[901px]:text-[18px]">{detail}</p>
            </div>
            {brokenAt !== null ? (
              <Link
                to={{ search: `?${withEntryParam(new URLSearchParams(location.search), brokenAt).toString()}` }}
                className="text-[18px] font-bold text-link underline underline-offset-4"
              >
                Show entry {brokenAt}
              </Link>
            ) : null}
          </div>
          <div className="flex flex-col items-start gap-3">
            {lastChecked ? (
              <p className="text-base">
                {failed ? 'Last tried' : 'Last checked'} <span className="whitespace-nowrap">{lastChecked}</span>
              </p>
            ) : null}
            <Button
              type="button"
              variant="chalk"
              size="street"
              className="disabled:border-2 disabled:border-current disabled:text-inherit"
              onClick={onCheck}
              disabled={checking}
            >
              Check again
            </Button>
          </div>
        </div>
      </StreetColumn>
    </Band>
  )
}

function describe(chain: ChainState): { headline: string; detail: string } {
  switch (chain.kind) {
    case 'checking':
      return { headline: 'Checking the line…', detail: 'Walking every entry from the first. Nothing is known yet.' }
    case 'failed':
      return {
        headline: "Couldn't check the line.",
        detail: `Nothing was checked, so this says nothing about the line either way. Reason: ${reasonOf(chain.error)}.`,
      }
    case 'broken':
      return {
        headline: chain.at === null ? 'The line is broken.' : `The line breaks at entry ${chain.at}.`,
        detail: `The check stopped at the first entry that does not match its record, after ${entries(chain.checked)}. Later entries were not checked.`,
      }
    case 'intact':
      return chain.checked === 0
        ? { headline: 'Nothing to check yet.', detail: 'The audit log has no entries.' }
        : {
            headline: 'The line is unbroken.',
            detail: `${entries(chain.checked)} checked. Each one matches its own hash and links to the one before it. This covers the whole log, whatever the filters below. It finds entries that were edited, but it can't tell if the newest entries were deleted.`,
          }
  }
}

const entries = (n: number) => `${n} ${n === 1 ? 'entry' : 'entries'}`
const reasonOf = (error: unknown) =>
  (error instanceof Error && error.message ? error.message : 'the request did not get an answer').replace(/\.$/, '')
