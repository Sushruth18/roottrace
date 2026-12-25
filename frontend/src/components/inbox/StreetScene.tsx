import { useState } from 'react'

import { RefreshFailed, RetryButton, StateNote } from '@/components/layout/Section'
import { SubmitAlertDialog } from '@/components/inbox/SubmitAlertDialog'
import { Band, StreetColumn } from '@/components/street/Band'
import { GroundNames, NightSky, StreetRow } from '@/components/street/StreetRow'
import { layOut } from '@/components/street/streetLayout'
import { Underground, UndergroundRoom } from '@/components/street/Underground'
import { pageTitle } from '@/lib/pageTitle'
import { streetHeading, streetSentence } from '@/lib/street'
import { useStreet } from '@/lib/useStreet'
import { cn } from '@/lib/utils'

/** The top of the Inbox: what is shaking right now, in words and as a street, and the open incidents under it. */
export function StreetScene() {
  const { street, isLoading, error, stale, retry } = useStreet()
  const layout = layOut(street)
  // Coming back to the Inbox the lists are there already, and so is the street: nothing comes in.
  const [waited] = useState(street === null)

  return (
    <>
      <title>{pageTitle('Inbox')}</title>
      <Band as="section" tone="sky" ground aria-label="The street" className="overflow-x-clip">
        <NightSky />
        <StreetColumn className="relative">
          <div className="flex items-end justify-between gap-x-10 gap-y-5 pt-3.5 max-sm:flex-col max-sm:items-stretch">
            {/* Read out when it changes: a building starts or stops shaking. */}
            <div role="status" className="flex min-w-0 flex-col gap-3">
              <h1 className="type-street-title">{street ? streetHeading(street) : 'Inbox'}</h1>
              {street || isLoading ? (
                <p className="max-w-[40em] text-[20px] leading-normal text-pretty">
                  {street ? streetSentence(street) : 'Loading incidents…'}
                </p>
              ) : null}
            </div>
            <SubmitAlertDialog />
          </div>

          {!street && !isLoading ? (
            <div className="flex flex-col items-start gap-3 pt-3">
              <StateNote tone="critical" className="py-0 text-base">
                {error instanceof Error ? error.message : 'Incidents could not be loaded.'}
              </StateNote>
              <RetryButton onRetry={retry} />
            </div>
          ) : null}
          {stale ? (
            <div className="pt-4">
              <RefreshFailed what={stale} error={error} onRetry={retry} />
            </div>
          ) : null}

          {/* Until the lists are in, the street stands there and says nothing. */}
          <div aria-hidden={street ? undefined : true} className={cn('street-stage pt-11', !street && 'street-quiet')}>
            <StreetRow street={street} layout={layout} />
          </div>
        </StreetColumn>
      </Band>
      <GroundNames layout={layout} />
      {street ? (
        <Underground street={street} layout={layout} arrives={waited} />
      ) : isLoading ? (
        <UndergroundRoom />
      ) : null}
    </>
  )
}
