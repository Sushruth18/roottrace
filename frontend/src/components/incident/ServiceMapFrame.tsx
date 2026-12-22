import type { ReactNode } from 'react'

import { Tile } from '@/components/incident/Tile'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { Service } from '@/types/api'

/** The graph's drawn height in px (DESIGN.md, Service map). */
export const MAP_HEIGHT_PX = 219

export interface ServiceMapFrameProps {
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
  className?: string
  children?: ReactNode
}

/**
 * The service map's tile, heading, filter line and the "Show all services" button: everything but the
 * graph. It is in the main bundle, so while the map's own code loads the tile is already in place, the
 * same as while the topology loads: nothing moves when the graph arrives.
 */
export function ServiceMapFrame({ selectedService, onSelectService, className, children }: ServiceMapFrameProps) {
  return (
    <Tile
      title="Service map"
      className={className}
      meta={
        selectedService ? (
          // The negative margin keeps the header its height, so the map does not move under the pointer.
          <Button type="button" variant="ghost" size="xs" className="-my-1" onClick={() => onSelectService(null)}>
            Show all services
          </Button>
        ) : null
      }
    >
      <p className="mb-2 text-[13px] text-ink-muted">
        {selectedService ? (
          <>
            Filtered to <span className="font-bold text-ink">{selectedService}</span>.
          </>
        ) : (
          'Select a service to filter hypotheses, signals and the timeline.'
        )}
      </p>
      {children ?? <MapPlaceholder />}
    </Tile>
  )
}

/**
 * What the map shows until its code or the topology has arrived: the graph's skeleton plus the room of the
 * legend and the "Edge metrics" line under it (invisible lines of the same type), so the tile keeps its
 * height when the graph replaces it and nothing below it moves.
 */
export function MapPlaceholder() {
  return (
    <div aria-hidden>
      <Skeleton className="w-full" style={{ height: MAP_HEIGHT_PX }} />
      <p className="invisible mt-2 text-[13px]">Legend</p>
      <p className="invisible mt-3 text-[13px]">Edge metrics</p>
    </div>
  )
}
