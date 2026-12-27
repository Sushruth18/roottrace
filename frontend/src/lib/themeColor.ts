/**
 * The browser's own chrome (the mobile address bar) takes the colour of the header, read from a token so no
 * colour is written here. The meta tag is created on first use; index.html has none, as it holds no colours.
 */
export function syncThemeColor(token: string) {
  if (typeof document === 'undefined') return
  const colour = getComputedStyle(document.documentElement).getPropertyValue(token).trim()
  if (!colour) return
  let meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
  if (!meta) {
    meta = document.createElement('meta')
    meta.name = 'theme-color'
    document.head.appendChild(meta)
  }
  meta.content = colour
}
