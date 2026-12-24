import { STREET_ORDER } from '@/lib/street'
import type { Service } from '@/types/api'

/** Which services an incident touched: one small block each, in street order, with the names below. */
export function ServiceBlocks({ services }: { services: readonly Service[] }) {
  return (
    <div className="flex flex-col gap-1">
      <span aria-hidden="true" className="street-blocks">
        {STREET_ORDER.map((service) => (
          <i key={service} data-on={services.includes(service) || undefined} />
        ))}
      </span>
      <span translate="no" className="text-[14px] wrap-anywhere">
        {STREET_ORDER.filter((service) => services.includes(service)).join(', ') || 'Not known'}
      </span>
    </div>
  )
}
