import {
  ReactFlow,
  type Edge,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { CSSProperties } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Section, StateNote } from '@/components/layout/Section'
import { Skeleton } from '@/components/ui/skeleton'
import { useTopology } from '@/lib/queries'
import type { Service, TopologyEdge, TopologyNode } from '@/types/api'

const NODE_POSITIONS: Record<Service, { x: number; y: number }> = {
  gateway: { x: 105, y: 0 },
  auth: { x: 0, y: 110 },
  catalog: { x: 105, y: 110 },
  order: { x: 210, y: 110 },
  inventory: { x: 95, y: 230 },
  payment: { x: 210, y: 230 },
  postgres: { x: 105, y: 350 },
}

function nodeStyle(node: TopologyNode, isSelected: boolean): CSSProperties {
  const base: CSSProperties = {
    width: 96,
    padding: '6px 8px',
    borderRadius: 'var(--radius)',
    fontFamily: 'var(--font-sans)',
    fontSize: '12px',
    textAlign: 'center',
    cursor: 'pointer',
    backgroundColor: 'var(--rt-panel)',
    color: 'var(--rt-ink)',
    border: '1px solid var(--rt-rule)',
  }

  if (node.role === 'origin') {
    base.border = '2px solid var(--rt-critical)'
    base.color = 'var(--rt-ink)'
    base.fontWeight = 700
  } else if (node.role === 'symptom') {
    base.backgroundColor = 'var(--rt-ground)'
    base.color = 'var(--rt-ink-muted)'
    base.border =
      node.anomaly === 'critical'
        ? '1px dashed var(--rt-critical)'
        : '1px dashed var(--rt-warning)'
  } else if (node.anomaly === 'warning') {
    base.border = '1px solid var(--rt-warning)'
  } else if (node.role === 'healthy') {
    base.color = 'var(--rt-ink-muted)'
  }

  if (isSelected) {
    base.outline = '2px solid var(--rt-accent)'
    base.outlineOffset = '2px'
  }

  return base
}

function formatEdgeLabel(edge: TopologyEdge): string | undefined {
  const parts: string[] = []
  if (edge.error_rate !== null && edge.error_rate > 0) {
    parts.push(`${(edge.error_rate * 100).toFixed(1)}% 5xx`)
  }
  if (edge.p95 !== null) {
    parts.push(`${edge.p95}ms`)
  }
  return parts.length > 0 ? parts.join(', ') : undefined
}

interface ServiceMapProps {
  incidentId: string
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
}

export function ServiceMap({
  incidentId,
  selectedService,
  onSelectService,
}: ServiceMapProps) {
  const { data: topology, isLoading, isError, error } = useTopology(incidentId)

  const nodes: Node[] = (topology?.nodes ?? []).map((n) => ({
    id: n.service,
    position: NODE_POSITIONS[n.service],
    data: {
      label: n.role === 'origin' ? `${n.service} (origin)` : n.service,
    },
    style: nodeStyle(n, selectedService === n.service),
    draggable: false,
    connectable: false,
  }))

  const edges: Edge[] = (topology?.edges ?? []).map((e) => {
    const elevated = e.error_rate !== null && e.error_rate >= 0.05
    return {
      id: `${e.from}->${e.to}`,
      source: e.from,
      target: e.to,
      label: formatEdgeLabel(e),
      style: {
        stroke: elevated ? 'var(--rt-critical)' : 'var(--rt-ink-muted)',
        strokeWidth: elevated ? 2 : 1,
      },
      labelStyle: {
        fill: elevated ? 'var(--rt-critical)' : 'var(--rt-ink-muted)',
        fontSize: 10,
        fontFamily: 'var(--font-sans)',
      },
      labelBgStyle: {
        fill: 'var(--rt-ground)',
        fillOpacity: 0.9,
      },
      animated: false,
    }
  })

  return (
    <Section
      title="Service map"
      description="Select a service to filter hypotheses, signals and the timeline."
      className="self-start"
      actions={
        selectedService ? (
          <Button type="button" variant="ghost" size="xs" onClick={() => onSelectService(null)}>
            Show all services
          </Button>
        ) : null
      }
    >
      {selectedService ? (
        <p className="text-sm text-foreground">
          Filtered to <span className="font-bold">{selectedService}</span>.
        </p>
      ) : null}

      {isLoading ? (
        <Skeleton className="h-[460px] w-full" />
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'The service map could not be loaded.'}
        </StateNote>
      ) : !topology ? (
        <StateNote>Service topology is not available from the backend yet.</StateNote>
      ) : (
        <div translate="no" className="h-[460px] w-full overflow-hidden border bg-ground">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            fitView
            fitViewOptions={{ padding: 0.16 }}
            nodesDraggable={false}
            nodesConnectable={false}
            // Edges do nothing when activated, so they are not tab stops.
            edgesFocusable={false}
            elementsSelectable={false}
            panOnDrag={false}
            zoomOnScroll={false}
            zoomOnPinch={false}
            zoomOnDoubleClick={false}
            proOptions={{ hideAttribution: true }}
            onNodeClick={(_event, node) => {
              const svc = node.id as Service
              onSelectService(selectedService === svc ? null : svc)
            }}
          />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="outline" className="border-2 border-critical text-foreground">
          Origin
        </Badge>
        <Badge variant="outline" className="border-dashed border-critical text-muted-foreground">
          Symptom
        </Badge>
        <Badge variant="outline" className="border-rule text-muted-foreground">
          Healthy
        </Badge>
      </div>
    </Section>
  )
}
