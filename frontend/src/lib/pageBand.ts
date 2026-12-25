/** The colours a band can have (DESIGN.md, Bands). components/street/street.css gives each its text and link colours. */
export type BandTone = 'sky' | 'sun' | 'coral' | 'paper' | 'fog' | 'amber' | 'layer-1' | 'layer-3'

export interface PageBand {
  tone: BandTone
  /** Rebuilt in the street look: the page draws its own bands, edge to edge, and the header joins the first one. */
  rebuilt: boolean
}

/** Each page's colour, by the start of its address. The first match counts. */
const BANDS: readonly (PageBand & { path: string })[] = [
  { path: '/inbox', tone: 'sky', rebuilt: true },
  { path: '/incidents', tone: 'sky', rebuilt: true },
  { path: '/evaluation', tone: 'sun', rebuilt: false },
  { path: '/audit', tone: 'layer-3', rebuilt: false },
]

/** The 404 page. */
const OTHER: PageBand = { tone: 'sky', rebuilt: false }

export function pageBand(pathname: string): PageBand {
  return BANDS.find(({ path }) => pathname === path || pathname.startsWith(`${path}/`)) ?? OTHER
}
