import {
  Background,
  ReactFlow,
  type Edge,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { CSSProperties } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
    borderRadius: '0.5rem',
    fontFamily: 'var(--font-mono)',
    fontSize: '12px',
    textAlign: 'center',
    cursor: 'pointer',
    backgroundColor: 'var(--rt-surface)',
    color: 'var(--rt-text)',
    border: '1px solid var(--rt-border)',
  }

  if (node.role === 'origin') {
    base.border = '2px solid var(--rt-critical)'
    base.color = 'var(--rt-text)'
  } else if (node.role === 'symptom') {
    base.backgroundColor = 'var(--rt-surface-raised)'
    base.color = 'var(--rt-text-muted)'
    base.border =
      node.anomaly === 'critical'
        ? '1px dashed var(--rt-critical)'
        : '1px dashed var(--rt-warning)'
  } else if (node.anomaly === 'warning') {
    base.border = '1px solid var(--rt-warning)'
  } else if (node.role === 'healthy') {
    base.color = 'var(--rt-text-muted)'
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
  return parts.length > 0 ? parts.join(' · ') : undefined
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
        stroke: elevated ? 'var(--rt-critical)' : 'var(--rt-border)',
        strokeWidth: elevated ? 2 : 1,
      },
      labelStyle: {
        fill: elevated ? 'var(--rt-critical)' : 'var(--rt-text-muted)',
        fontSize: 10,
        fontFamily: 'var(--font-mono)',
      },
      labelBgStyle: {
        fill: 'var(--rt-background)',
        fillOpacity: 0.9,
      },
      animated: false,
    }
  })

  return (
    <Card className="gap-4 self-start">
      <CardHeader className="gap-2">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="text-sm font-medium">Service map</CardTitle>
          {selectedService ? (
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => onSelectService(null)}
            >
              Clear
            </Button>
          ) : null}
        </div>
        <CardDescription>
          Click a service node to filter hypotheses and changes.
        </CardDescription>
        {selectedService ? (
          <div>
            <Badge variant="outline" className="border-primary/50 font-mono text-xs text-primary">
              Filtered by: {selectedService}
            </Badge>
          </div>
        ) : null}
      </CardHeader>

      <CardContent className="flex flex-col gap-4">
        {isLoading ? (
          <Skeleton className="h-[460px] w-full" />
        ) : isError ? (
          <div className="flex h-[460px] items-center justify-center rounded-lg border border-critical/40 bg-critical/5 p-4 text-xs text-critical">
            {error instanceof Error ? error.message : 'Failed to load service topology.'}
          </div>
        ) : !topology ? (
          <div className="flex h-[460px] items-center justify-center rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
            Service topology not yet available on backend.
          </div>
        ) : (
          <div className="h-[460px] w-full overflow-hidden rounded-lg border bg-background">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              fitView
              fitViewOptions={{ padding: 0.16 }}
              nodesDraggable={false}
              nodesConnectable={false}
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
            >
              <Background color="var(--rt-border)" gap={16} />
            </ReactFlow>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <Badge variant="outline" className="border-critical font-mono text-xs text-foreground">
            origin
          </Badge>
          <Badge
            variant="outline"
            className="border-dashed border-critical bg-surface-raised font-mono text-xs text-muted-foreground"
          >
            symptom
          </Badge>
          <Badge variant="outline" className="font-mono text-xs text-muted-foreground">
            healthy
          </Badge>
        </div>
      </CardContent>
    </Card>
  )
}
