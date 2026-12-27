import { Link, useNavigate } from 'react-router'

import { ServiceBlocks } from '@/components/street/ServiceBlocks'
import { StreetTableCell, StreetTableRow } from '@/components/street/StreetTable'
import { isPlainRowClick } from '@/lib/rowClick'
import { INCIDENT_STATUS_LABELS, SEVERITY_LABELS } from '@/lib/statusStyles'
import { formatIstMinute } from '@/lib/time'
import type { IncidentSummary } from '@/types/api'

export function IncidentRow({ incident, showStatus = false }: { incident: IncidentSummary; showStatus?: boolean }) {
  const navigate = useNavigate()
  const href = `/incidents/${incident.id}`

  return (
    <StreetTableRow
      // A mouse shortcut for the link below; keyboard and new-tab gestures go through the link.
      onClick={(event) => {
        if (isPlainRowClick(event)) navigate(href)
      }}
      className="cursor-pointer has-[a:focus-visible]:bg-current/5"
    >
      <StreetTableCell>
        <Link
          to={href}
          translate="no"
          className="font-mono font-medium whitespace-nowrap text-link underline underline-offset-4"
        >
          {incident.id}
        </Link>
      </StreetTableCell>
      <StreetTableCell className="max-[700px]:order-1 max-[700px]:col-span-2">
        <span className="block text-[18px] font-bold wrap-anywhere">{incident.title}</span>
        <span className="text-[14px]">
          {SEVERITY_LABELS[incident.severity]}
          {showStatus ? `, ${INCIDENT_STATUS_LABELS[incident.status].toLowerCase()}` : null}
        </span>
      </StreetTableCell>
      <StreetTableCell className="max-[700px]:order-2">
        <ServiceBlocks services={incident.services} />
      </StreetTableCell>
      <StreetTableCell className="max-[700px]:order-3 max-[700px]:text-right">
        {incident.alert_count}
        {/* Stacked on a phone, the column headings are out of sight. */}
        <span className="min-[701px]:hidden">{incident.alert_count === 1 ? ' alert' : ' alerts'}</span>
      </StreetTableCell>
      <StreetTableCell className="whitespace-nowrap max-[700px]:text-right">
        {formatIstMinute(incident.opened_at)}
        <span className="min-[701px]:hidden"> IST</span>
      </StreetTableCell>
    </StreetTableRow>
  )
}
