import { Link } from 'react-router'

import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" subtitle="There is nothing at this address." />
      <div>
        <Button asChild>
          <Link to="/">Back to Inbox</Link>
        </Button>
      </div>
    </>
  )
}
