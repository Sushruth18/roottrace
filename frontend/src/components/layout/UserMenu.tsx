import { CircleUserIcon } from 'lucide-react'

import { Button } from '@/components/ui/button'

/** Placeholder: identity and sign-out arrive with backend auth. */
export function UserMenu() {
  return (
    <Button variant="band" size="icon-street" aria-label="User menu (not available yet)" disabled>
      <CircleUserIcon />
    </Button>
  )
}
