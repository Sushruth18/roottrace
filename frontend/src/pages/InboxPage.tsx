import { IncidentList } from '@/components/inbox/IncidentList'
import { LatestAlerts } from '@/components/inbox/LatestAlerts'
import { StreetScene } from '@/components/inbox/StreetScene'

export function InboxPage() {
  return (
    <>
      <StreetScene />
      <IncidentList />
      <LatestAlerts />
    </>
  )
}
