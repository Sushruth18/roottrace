import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router/dom'

// Self-hosted variable fonts (bundled by Vite): Archivo with its width axis, JetBrains Mono by weight.
import '@fontsource-variable/archivo/wdth.css'
import '@fontsource-variable/jetbrains-mono/wght.css'
import './index.css'

import { Providers } from '@/app/providers'
import { createAppRouter } from '@/app/router'

/**
 * The first render waits for the two bundled faces (at most 600 ms), so no text reflows when a font swaps in:
 * no layout jump on first load. Both are local files, so this is usually a few milliseconds.
 */
function fontsReady(): Promise<unknown> {
  if (!document.fonts?.load) return Promise.resolve()
  const faces = ['400 15px "Archivo Variable"', '500 13px "JetBrains Mono Variable"']
  return Promise.race([
    Promise.all(faces.map((face) => document.fonts.load(face))).catch(() => undefined),
    new Promise((resolve) => setTimeout(resolve, 600)),
  ])
}

void Promise.all([createAppRouter(), fontsReady()]).then(([router]) =>
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <Providers>
        <RouterProvider router={router} />
      </Providers>
    </StrictMode>,
  ),
)
