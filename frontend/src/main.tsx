import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router/dom'

// Self-hosted variable fonts (bundled by Vite): Archivo with its width axis, JetBrains Mono by weight.
import '@fontsource-variable/archivo/wdth.css'
import '@fontsource-variable/jetbrains-mono/wght.css'
import './index.css'

import { Providers } from '@/app/providers'
import { createAppRouter } from '@/app/router'

void createAppRouter().then((router) =>
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <Providers>
        <RouterProvider router={router} />
      </Providers>
    </StrictMode>,
  ),
)
