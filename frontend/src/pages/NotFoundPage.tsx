import { Link } from 'react-router'

import { Logo } from '@/components/layout/Logo'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <>
      <Logo className="mb-6 size-10 text-foreground" />
      <PageHeader title="Page not found" subtitle="There is nothing at this address." />
      <div>
        <Button asChild>
          <Link to="/inbox">Back to Inbox</Link>
        </Button>
      </div>
    </>
  )
}
