// What a link preview and a search result show: the description and share image in index.html, which work
// without JavaScript because they are in the HTML itself.
import { describe, expect, it } from 'vitest'

import indexHtml from '../../index.html?raw'

const DESCRIPTION =
  'When a website breaks, every part of it shakes at once. %PRODUCT_NAME% is an AI assistant that follows the damage down to where it started, shows you the proof, and suggests a fix.'

function meta(attr: 'name' | 'property', key: string): string | null {
  const match = new RegExp(`<meta ${attr}="${key}" content="([^"]*)" />`).exec(indexHtml)
  return match ? match[1] : null
}

describe('index.html', () => {
  it('has the description, for search results and previews', () => {
    expect(meta('name', 'description')).toBe(DESCRIPTION)
    expect(meta('property', 'og:description')).toBe(DESCRIPTION)
  })

  it('has a title and type for previews', () => {
    expect(meta('property', 'og:title')).toBe('Everything’s shaking. Follow the crack – %PRODUCT_NAME%')
    expect(indexHtml).toContain('<title>Everything’s shaking. Follow the crack – %PRODUCT_NAME%</title>')
    expect(meta('property', 'og:type')).toBe('website')
    expect(meta('property', 'og:site_name')).toBe('%PRODUCT_NAME%')
  })

  it('points at a 1200×630 share image that exists, with its alt text', () => {
    expect(meta('property', 'og:image')).toBe('/share.png')
    expect(meta('property', 'og:image:width')).toBe('1200')
    expect(meta('property', 'og:image:height')).toBe('630')
    expect(meta('property', 'og:image:alt')).toMatch(/payment 1\.5\.0/)
    expect(meta('name', 'twitter:card')).toBe('summary_large_image')
    // The picture still shows the earlier hero, and the alt text describes the picture: change them together.
    // The image itself (that it exists and is 1200×630) is checked by shareImage.test.mjs, under node.
  })
})
