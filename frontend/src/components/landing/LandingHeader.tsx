import { Link } from 'react-router'

import { Logo } from '@/components/layout/Logo'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { Button } from '@/components/ui/button'
import { PRODUCT_NAME } from '@/lib/brand'
import { focusableUntilBlur } from '@/lib/focusUntilBlur'
import { publishHeaderHeight } from '@/lib/headerHeight'

const SECTIONS = [
  { href: '#how-it-works', label: 'How it works' },
  { href: '#results', label: 'Results' },
]

/**
 * The landing page's header: the same sticky tile bar as the app's, with the page's own links. On a phone
 * the section links take a second row, so nothing is hidden.
 */
export function LandingHeader() {
  return (
    <header
      ref={publishHeaderHeight}
      className="sticky top-0 z-40 border-b bg-tile px-6 max-sm:px-4"
    >
      <a
        href="#main-content"
        onClick={() => {
          const main = document.getElementById('main-content')
          if (main) focusableUntilBlur(main)
        }}
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-control focus:bg-tile focus:px-3 focus:py-2 focus:text-sm focus:font-bold focus:text-foreground"
      >
        Skip to main content
      </a>
      <div className="mx-auto flex max-w-[1180px] flex-wrap items-center gap-x-6 gap-y-1 py-2 sm:h-14 sm:py-0">
        <Link
          to="/"
          translate="no"
          className="group flex items-center gap-2 text-base font-bold text-foreground underline-offset-4"
        >
          <Logo className="translate-y-[0.5px]" />
          <span className="group-hover:underline">{PRODUCT_NAME}</span>
        </Link>
        <nav aria-label="On this page" className="flex items-center gap-2 max-sm:order-last max-sm:w-full max-sm:-ml-2.5">
          {SECTIONS.map(({ href, label }) => (
            <a
              key={href}
              href={href}
              className="rounded-control px-2.5 py-1.5 text-[15px] text-muted-foreground hover:bg-tile-2 hover:text-foreground"
            >
              {label}
            </a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          <ThemeSwitch />
          <Button asChild>
            <Link to="/inbox">Open the app</Link>
          </Button>
        </div>
      </div>
    </header>
  )
}
