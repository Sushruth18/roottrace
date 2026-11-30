import { createBrowserRouter } from 'react-router'

import { AppShell } from '@/components/layout/AppShell'
import { AuditPage } from '@/pages/AuditPage'
import { EvaluationPage } from '@/pages/EvaluationPage'
import { InboxPage } from '@/pages/InboxPage'
import { IncidentWorkspacePage } from '@/pages/IncidentWorkspacePage'
import { NotFoundPage } from '@/pages/NotFoundPage'

export const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { index: true, element: <InboxPage /> },
      // Tab lives in the URL: /incidents/:id?tab=diagnosis|signals|timeline|actions
      { path: 'incidents/:id', element: <IncidentWorkspacePage /> },
      { path: 'evaluation', element: <EvaluationPage /> },
      { path: 'audit', element: <AuditPage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
])
