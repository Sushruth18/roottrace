import { lazy, Suspense, type ComponentProps } from 'react'

import { ServiceMapFrame } from '@/components/incident/ServiceMapFrame'

/** The map's graph code is a chunk of its own, loaded the first time an incident board is shown. */
const ServiceMap = lazy(async () => ({ default: (await import('@/components/incident/ServiceMap')).ServiceMap }))

type Props = ComponentProps<typeof ServiceMap>

/** The service map; until its code has loaded, its tile with the same skeleton as while the topology loads. */
export function LazyServiceMap(props: Props) {
  return (
    <Suspense
      fallback={
        <ServiceMapFrame
          selectedService={props.selectedService}
          onSelectService={props.onSelectService}
          className={props.className}
        />
      }
    >
      <ServiceMap {...props} />
    </Suspense>
  )
}
