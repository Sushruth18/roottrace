import { ChevronRightIcon } from 'lucide-react'
import type { KeyboardEvent } from 'react'

import { MAP_HEIGHT_PX, MapPlaceholder, ServiceMapFrame } from '@/components/incident/ServiceMapFrame'
import { ScrollBox } from '@/components/layout/ScrollBox'
import { LoadFailed, StateNote } from '@/components/layout/Section'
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
import { useEvidenceList, useTopology } from '@/lib/queries'
import { shortMs, timeLostByService, type TimeLost } from '@/lib/timeLost'
import { cn } from '@/lib/utils'
import type {
  HypothesisView,
  IncidentTopology,
  Service,
  TopologyEdge,
  TopologyNode,
} from '@/types/api'

/**
 * 15-unit labels render at 14px (DESIGN.md), whatever the number of services. The graph never draws
 * narrower than this scale allows, so the 14-unit origin label stays at 13px or more; where the tile is
 * narrower (a phone), the graph scrolls sideways in its own box.
 */
const PX_PER_UNIT = MAP_HEIGHT_PX / 234
/** A call with this share of 5xx or more is drawn as an error edge. */
const ERROR_EDGE_RATE = 0.05
/** Room above the top row for the time lost, in view box units. */
const TIME_LOST_ROOM = 14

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
  timeLost,
  selectedService,
  onSelectService,
}: {
  topology: IncidentTopology
  originLabel: OriginLabel
  /** Set when the origin is the earlier run's answer: "From the earlier run, started …". */
  originFrom: string | null
  /** By called service: drawn above it, because the figure is over all of its callers. */
  timeLost: ReadonlyMap<string, TimeLost>
  selectedService: Service | null
  onSelectService: (service: Service | null) => void
}) {
  const layout = layoutServiceMap(
    topology.nodes.map((n) => n.service),
    topology.edges,
  )
  const nodeByName = new Map<string, TopologyNode>(topology.nodes.map((n) => [n.service, n]))
  const edgeByName = new Map(topology.edges.map((e) => [`${e.from} ${e.to}`, e]))
  const room = timeLost.size > 0 ? TIME_LOST_ROOM : 0
  const { x, width } = layout.viewBox
  const y = layout.viewBox.y - room
  const height = layout.viewBox.height + room

  const origin = topology.nodes.find((n) => n.role === 'origin')?.service
  const calls = layout.edges.map((e) => `${e.from} calls ${e.to}`).join(', ')
  const from = originFrom ? `, ${originFrom.charAt(0).toLowerCase()}${originFrom.slice(1)}` : ''
  const lost = [...timeLost]
    .map(
      ([service, { callers, beforeMs, duringMs }]) =>
        `${callers.join(' and ')} to ${service}, ${shortMs(beforeMs)} ms before and ${shortMs(duringMs)} ms during the incident`,
    )
    .join('; ')
  const label = `Service map: ${calls}. ${origin ? `${origin} is the ${originLabel.toLowerCase()}${from}.` : 'No likely origin yet.'}${lost ? ` Median time lost per call: ${lost}.` : ''}`

  return (
    <svg
      role="group"
      aria-label={label}
      viewBox={`${x} ${y} ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      className="block w-full"
      style={{ height: Math.round(height * PX_PER_UNIT), minWidth: Math.round(width * PX_PER_UNIT) }}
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
            {timeLost.has(service) ? (
              <text
                data-time-lost
                x={box.x + box.width / 2}
                y={box.y - 7}
                textAnchor="middle"
                strokeWidth={9}
                strokeLinejoin="round"
                paintOrder="stroke"
                className="fill-ink stroke-paper text-[14px]"
              >
                {`${shortMs(timeLost.get(service)!.beforeMs)} → ${shortMs(timeLost.get(service)!.duringMs)} ms`}
              </text>
            ) : null}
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
  /** The run on the page: its stored evidence gives the time lost on calls. */
  evidenceOf?: string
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
  evidenceOf = '',
  className,
}: ServiceMapProps) {
  const { data: fetched, isLoading, isError, error, refetch } = useTopology(incidentId)
  const { data: evidence } = useEvidenceList(evidenceOf)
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
  const drawnServices = new Set<string>(topology?.nodes.map((n) => n.service))
  const timeLost = new Map([...timeLostByService(evidence)].filter(([service]) => drawnServices.has(service)))
  const originFrom = fromEarlier ? (earlier?.label ?? null) : null

  return (
    <ServiceMapFrame selectedService={selectedService} onSelectService={onSelectService} className={className}>
      {isLoading ? (
        <MapPlaceholder />
      ) : isError ? (
        <LoadFailed error={error} fallback="The service map could not be loaded." onRetry={() => void refetch()} />
      ) : !topology ? (
        <StateNote>Service topology is not available from the backend yet.</StateNote>
      ) : (
        <>
          <ScrollBox label="Service map">
            <div translate="no">
              <Graph
                topology={topology}
                originLabel={originLabel}
                originFrom={originFrom}
                timeLost={timeLost}
                selectedService={selectedService}
                onSelectService={onSelectService}
              />
            </div>
          </ScrollBox>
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
          {timeLost.size > 0 ? (
            <p className="mt-2 max-w-[60ch] text-[13px] text-ink-muted">
              Above a service: median time lost per call on the way to it, before → during the incident.
              {[...timeLost.values()].some((t) => t.beforeMs < 0 || t.duringMs < 0)
                ? ' Below zero, the caller stopped waiting before the service was done.'
                : null}
            </p>
          ) : null}
          <EdgeMetrics edges={topology.edges} />
        </>
      )}
    </ServiceMapFrame>
  )
}
