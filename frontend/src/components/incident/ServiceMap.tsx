import { ChevronRightIcon } from 'lucide-react'
import type { KeyboardEvent } from 'react'

import { Tile } from '@/components/incident/Tile'
import { StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { correctOrigin, type OriginLabel } from '@/lib/correctedOrigin'
import { answerOf } from '@/lib/trustLine'
import { fitLabel, layoutServiceMap } from '@/lib/mapLayout'
import { useTopology } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type {
  HypothesisView,
  IncidentTopology,
  Service,
  TopologyEdge,
  TopologyNode,
} from '@/types/api'

/** 15-unit labels render at 14px (DESIGN.md), whatever the number of services. */
const PX_PER_UNIT = 219 / 234
/** A call with this share of 5xx or more is drawn as an error edge. */
const ERROR_EDGE_RATE = 0.05

type Look = 'origin' | 'alerting' | 'quiet'

function lookOf(node: TopologyNode | undefined): Look {
  if (node?.role === 'origin') return 'origin'
  return node && (node.anomaly !== 'none' || node.role === 'symptom') ? 'alerting' : 'quiet'
}

const NODE_STYLES: Record<Look, { className: string; strokeWidth: number }> = {
  origin: { className: 'fill-critical-tint stroke-critical', strokeWidth: 3.5 },
  alerting: { className: 'fill-tile stroke-warning', strokeWidth: 2.5 },
  quiet: { className: 'fill-tile stroke-line-strong', strokeWidth: 1.5 },
}

const ROLE_WORDS: Record<TopologyNode['role'], string> = {
  origin: 'likely origin',
  symptom: 'shows symptoms',
  healthy: 'no symptoms',
  unknown: 'role unknown',
}

function describeNode(
  node: TopologyNode | undefined,
  service: string,
  originLabel: OriginLabel,
): string {
  if (!node) return service
  const alerts = node.anomaly === 'none' ? 'no alerts' : `${node.anomaly} alerts`
  const role = node.role === 'origin' ? originLabel.toLowerCase() : ROLE_WORDS[node.role]
  return `${service}: ${role}, ${alerts}`
}

const isErrorEdge = (edge: TopologyEdge | undefined) =>
  (edge?.error_rate ?? 0) >= ERROR_EDGE_RATE

function Graph({
  topology,
  originLabel,
  originFrom,
  selectedService,
  onSelectService,
}: {
  topology: IncidentTopology
  originLabel: OriginLabel
  /** Set when the origin is the earlier run's answer: "From the earlier run, started …". */
  originFrom: string | null
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
}) {
  const layout = layoutServiceMap(
    topology.nodes.map((n) => n.service),
    topology.edges,
  )
  const nodeByName = new Map<string, TopologyNode>(topology.nodes.map((n) => [n.service, n]))
  const edgeByName = new Map(topology.edges.map((e) => [`${e.from} ${e.to}`, e]))
  const { x, y, width, height } = layout.viewBox

  const origin = topology.nodes.find((n) => n.role === 'origin')?.service
  const calls = layout.edges.map((e) => `${e.from} calls ${e.to}`).join(', ')
  const from = originFrom ? `, ${originFrom.charAt(0).toLowerCase()}${originFrom.slice(1)}` : ''
  const label = `Service map: ${calls}. ${origin ? `${origin} is the ${originLabel.toLowerCase()}${from}.` : 'No likely origin yet.'}`

  return (
    <svg
      role="group"
      aria-label={label}
      viewBox={`${x} ${y} ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      className="block w-full"
      style={{ height: Math.round(height * PX_PER_UNIT) }}
    >
      {layout.edges.map((edge) => {
        const error = isErrorEdge(edgeByName.get(`${edge.from} ${edge.to}`))
        return (
          <path
            key={`${edge.from} ${edge.to}`}
            d={edge.path}
            fill="none"
            strokeWidth={error ? 2.5 : 1.5}
            className={error ? 'stroke-critical' : 'stroke-line-strong'}
          />
        )
      })}

      {layout.nodes.map((box) => {
        const service = box.service as Service
        const node = nodeByName.get(box.service)
        const look = lookOf(node)
        const selected = selectedService === service
        const toggle = () => onSelectService(selected ? null : service)
        const onKeyDown = (event: KeyboardEvent) => {
          if (event.key !== 'Enter' && event.key !== ' ') return
          event.preventDefault()
          toggle()
        }
        const rect = { x: box.x, y: box.y, width: box.width, height: box.height, rx: 7 }

        return (
          <g
            key={service}
            data-map-node
            data-look={look}
            role="button"
            tabIndex={0}
            aria-label={`Filter by ${service}`}
            aria-pressed={selected}
            onClick={toggle}
            onKeyDown={onKeyDown}
            className="group cursor-pointer"
          >
            <title>{describeNode(node, service, originLabel)}</title>
            {selected ? (
              <rect
                x={box.x - 3.5}
                y={box.y - 3.5}
                width={box.width + 7}
                height={box.height + 7}
                rx={10}
                fill="none"
                strokeWidth={2}
                className="stroke-link"
              />
            ) : null}
            {/* Opaque base: the origin tint is translucent at night and edges run behind. */}
            <rect {...rect} className="fill-tile" />
            <rect
              {...rect}
              strokeWidth={NODE_STYLES[look].strokeWidth}
              className={cn(NODE_STYLES[look].className)}
            />
            <text
              x={box.x + box.width / 2}
              y={box.y + box.height / 2}
              textAnchor="middle"
              dominantBaseline="central"
              className="fill-ink text-[15px] font-bold"
            >
              {fitLabel(service, box.width)}
            </text>
            <rect
              x={box.x + 4}
              y={box.y + 4}
              width={box.width - 8}
              height={box.height - 8}
              rx={4}
              fill="none"
              strokeWidth={2}
              className="stroke-link opacity-0 group-focus-visible:opacity-100"
            />
            {look === 'origin' ? (
              <text
                x={box.x + box.width / 2}
                y={box.y + box.height + 15}
                textAnchor="middle"
                className="fill-critical-text text-[14px] font-bold"
              >
                {originLabel}
              </text>
            ) : null}
          </g>
        )
      })}
    </svg>
  )
}

const legend = (originLabel: OriginLabel): { look: Look; label: string; swatch: string }[] => [
  { look: 'origin', label: originLabel, swatch: 'border-critical' },
  { look: 'alerting', label: 'Alerting', swatch: 'border-warning' },
  { look: 'quiet', label: 'Quiet', swatch: 'border-line-strong' },
]

/** What the drawing has no room for: each call's error rate and latency. */
function EdgeMetrics({ edges }: { edges: TopologyEdge[] }) {
  const reported = edges.some((e) => e.error_rate !== null || e.p95 !== null)
  return (
    <details className="group mt-3">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-[13px] font-bold text-ink-muted [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="size-4 shrink-0 group-open:rotate-90" aria-hidden />
        Edge metrics
      </summary>
      <div className="pt-2">
        {reported ? (
          <Table scrollLabel="Edge metrics">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>From</TableHead>
                <TableHead>To</TableHead>
                <TableHead>5xx rate</TableHead>
                <TableHead>p95</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody translate="no">
              {edges.map((edge) => (
                <TableRow key={`${edge.from} ${edge.to}`} className="hover:bg-transparent">
                  <TableCell>{edge.from}</TableCell>
                  <TableCell>{edge.to}</TableCell>
                  <TableCell
                    className={cn(isErrorEdge(edge) && 'font-bold text-critical-text')}
                  >
                    {edge.error_rate === null ? '—' : `${(edge.error_rate * 100).toFixed(1)}%`}
                  </TableCell>
                  <TableCell>{edge.p95 === null ? '—' : `${edge.p95} ms`}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-sm text-ink-muted">The backend reports no per-call metrics.</p>
        )}
      </div>
    </details>
  )
}

interface ServiceMapProps {
  incidentId: string
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
  /** The rank-1 answer: a person's correction moves the origin. */
  answer?: HypothesisView
  /** A run is in progress: no origin is drawn, because none has been answered yet. */
  withholdOrigin?: boolean
  /**
   * The latest run ended without an answer and the page shows the earlier run's answer: the origin drawn is
   * that answer's, labelled with where it is from. The topology's own origin is not used then.
   */
  earlier?: { answer: HypothesisView; label: string } | null
  className?: string
}

/** Marks `service` as the origin and nothing else. */
function withOrigin(topology: IncidentTopology, service: Service): IncidentTopology {
  const listed = topology.nodes.some((n) => n.service === service)
  const nodes = topology.nodes.map((node) =>
    node.service === service
      ? { ...node, role: 'origin' as const }
      : node.role === 'origin'
        ? { ...node, role: 'unknown' as const }
        : node,
  )
  if (!listed) nodes.push({ service, anomaly: 'none', role: 'origin' })
  return { ...topology, nodes }
}

export function ServiceMap({
  incidentId,
  selectedService,
  onSelectService,
  answer,
  withholdOrigin = false,
  earlier = null,
  className,
}: ServiceMapProps) {
  const { data: fetched, isLoading, isError, error } = useTopology(incidentId)
  const reported =
    fetched && withholdOrigin
      ? {
          ...fetched,
          nodes: fetched.nodes.map((node) =>
            node.role === 'origin' ? { ...node, role: 'unknown' as const } : node,
          ),
        }
      : fetched
  const fromEarlier = earlier && !withholdOrigin ? answerOf(earlier.answer) : null
  const drawn =
    reported && earlier && fromEarlier
      ? {
          topology: withOrigin(reported, fromEarlier.service),
          originLabel: (fromEarlier.struckService ? 'Corrected origin' : 'Likely origin') as OriginLabel,
        }
      : reported
        ? correctOrigin(reported, answer)
        : null
  const topology = drawn?.topology
  const originLabel = drawn?.originLabel ?? 'Likely origin'
  const originFrom = fromEarlier ? (earlier?.label ?? null) : null

  return (
    <Tile
      title="Service map"
      className={className}
      meta={
        selectedService ? (
          // The negative margin keeps the header its height, so the map does not move under the pointer.
          <Button
            type="button"
            variant="ghost"
            size="xs"
            className="-my-1"
            onClick={() => onSelectService(null)}
          >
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

      {isLoading ? (
        <Skeleton className="h-[219px] w-full" />
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'The service map could not be loaded.'}
        </StateNote>
      ) : !topology ? (
        <StateNote>Service topology is not available from the backend yet.</StateNote>
      ) : (
        <>
          <div translate="no">
            <Graph
              topology={topology}
              originLabel={originLabel}
              originFrom={originFrom}
              selectedService={selectedService}
              onSelectService={onSelectService}
            />
          </div>
          {originFrom ? (
            <p data-earlier-run="" className="mt-2 text-[13px] font-bold text-ink">
              <span className="font-normal text-ink-muted">{originLabel}:</span> <span>{originFrom}</span>
            </p>
          ) : null}
          <ul aria-label="Legend" className="mt-2 flex flex-wrap gap-4 text-[13px] text-ink-muted">
            {legend(originLabel).map(({ look, label, swatch }) => (
              <li key={look} className="flex items-center gap-1.5">
                <span aria-hidden className={cn('h-2.5 w-3.5 rounded-xs border-[2.5px]', swatch)} />
                {label}
              </li>
            ))}
          </ul>
          <EdgeMetrics edges={topology.edges} />
        </>
      )}
    </Tile>
  )
}
