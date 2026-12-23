import { useId } from 'react'
import { Link } from 'react-router'

import darkAt1 from '@/landing/assets/answer-dark.webp'
import darkAt2 from '@/landing/assets/answer-dark@2x.webp'
import lightAt1 from '@/landing/assets/answer-light.webp'
import lightAt2 from '@/landing/assets/answer-light@2x.webp'
import { INC17 } from '@/landing/inc0017'

/**
 * The real app: the live INC-0017 Diagnosis tab, captured from the running app on 2026-12-23 (1480px wide,
 * 2x) and cropped to the top of the answer tile, through the confidence breakdown. One image per theme;
 * only the one for the theme on screen is shown, and, being lazy, only it is fetched. The width and height
 * hold the space before it arrives, so nothing moves.
 */

const WIDTH = 829
const HEIGHT = 620
const id = INC17.incident.id.value

const ALT = `${id} in Hypocenter's Diagnosis tab, cropped to the answer. Rank 1 of 1, tagged Confirmed-by-remediation, written by ${INC17.cause.model.value}. The answer is payment, a deployment regression with high confidence: deployment E-C-001 updated payment to version 1.5.0 at 12:21:51Z, and version 1.5.0 causes a currency rounding error on charges, with a 60.87% 5xx error ratio against 0% on 1.4.0, which order and then gateway pass on as HTTP 502. Each claim carries its evidence ID as a chip. Supporting evidence (4) lists E-C-001, E-L-003 and E-T-002, then the confidence breakdown: verified share, agreement and coverage 100%, contradiction penalty 0%.`

export function AppScreenshot() {
  const captionId = useId()
  return (
    <figure
      aria-labelledby={captionId}
      className="grid items-start gap-x-12 gap-y-4 lg:grid-cols-[minmax(0,829px)_minmax(0,1fr)]"
    >
      <div className="min-w-0">
        <img
          src={lightAt1}
          srcSet={`${lightAt1} 1x, ${lightAt2} 2x`}
          width={WIDTH}
          height={HEIGHT}
          loading="lazy"
          decoding="async"
          alt={ALT}
          className="block h-auto w-full dark:hidden"
        />
        <img
          src={darkAt1}
          srcSet={`${darkAt1} 1x, ${darkAt2} 2x`}
          width={WIDTH}
          height={HEIGHT}
          loading="lazy"
          decoding="async"
          alt={ALT}
          className="hidden h-auto w-full dark:block"
        />
      </div>
      <figcaption className="flex max-w-prose flex-col gap-3 text-[15px] leading-normal text-foreground">
        <span id={captionId}>
          The recorded {id} in the app’s Diagnosis tab, cropped to the answer: the likely cause, the line that shows how
          far it has been checked, who wrote it, and the evidence behind each claim.
        </span>
        <Link to={`/incidents/${id}`} className="font-bold text-link underline-offset-4 hover:underline">
          Open {id} in the app
        </Link>
      </figcaption>
    </figure>
  )
}
