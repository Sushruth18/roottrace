/**
 * Service map layout, computed from the topology so a service the UI has never heard of still draws.
 * Columns are call depth from the entry service (longest path, so calls point rightwards); services
 * in a column are stacked by name. Units are SVG view box units.
 */

export interface MapCall {
  from: string
  to: string
}

export interface MapBox {
  service: string
  layer: number
  x: number
  y: number
  width: number
  height: number
}

export interface MapPath {
  from: string
  to: string
  path: string
  /** For a call that skips columns: the height at which it passes the boxes in between. */
  lane?: number
}

export interface MapLayout {
  nodes: MapBox[]
  edges: MapPath[]
  viewBox: { x: number; y: number; width: number; height: number }
}

const NODE_HEIGHT = 34
const MIN_WIDTH = 80
const MAX_WIDTH = 180
const CHAR_WIDTH = 7.8 // 15px bold Archivo, on average
const TEXT_PADDING = 14
const COLUMN_GAP = 24
const ROW_GAP = 48
const SIDE_ROOM = 6 // the selection ring of the outer columns
const TOP_ROOM = 12 // a lane above the top row
const BOTTOM_ROOM = 22 // a lane, or the "Likely origin" label, below the bottom row
const LANE_CLEARANCE = 10

/** The label as drawn in a box of this width; the full name stays in the node's accessible text. */
export function fitLabel(name: string, width: number): string {
  const max = Math.floor((width - TEXT_PADDING) / CHAR_WIDTH)
  return name.length <= max ? name : `${name.slice(0, max - 1)}…`
}

const byName = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0)
const round = (n: number) => Math.round(n * 10) / 10

/** Longest path from the services nothing calls. Calls that close a cycle do not push anything down. */
function layerServices(names: string[], callees: Map<string, string[]>): Map<string, number> {
  const called = new Set([...callees.values()].flat())
  const roots = [...names.filter((n) => !called.has(n)), ...names.filter((n) => called.has(n))]

  const state = new Map<string, 'open' | 'done'>()
  const finished: string[] = []
  const forward = new Map<string, string[]>(names.map((n) => [n, []]))
  const visit = (name: string) => {
    state.set(name, 'open')
    for (const next of callees.get(name) ?? []) {
      if (state.get(next) === 'open') continue // closes a cycle
      forward.get(name)!.push(next)
      if (!state.has(next)) visit(next)
    }
    state.set(name, 'done')
    finished.push(name)
  }
  for (const name of roots) if (!state.has(name)) visit(name)

  const layer = new Map<string, number>(names.map((n) => [n, 0]))
  for (const name of finished.reverse()) {
    for (const next of forward.get(name)!) {
      layer.set(next, Math.max(layer.get(next)!, layer.get(name)! + 1))
    }
  }
  return layer
}

/** How far each service is from the shop front, by who calls whom: 0 for one nothing calls. */
export function callDepth(calls: readonly MapCall[]): Map<string, number> {
  const names = [...new Set(calls.flatMap((c) => [c.from, c.to]))].sort(byName)
  const callees = new Map(names.map((n) => [n, calls.filter((c) => c.from === n && c.to !== n).map((c) => c.to).sort(byName)]))
  return layerServices(names, callees)
}

/** A height that misses every box in the columns being passed, as close to the two ends as possible. */
function freeLane(boxes: MapBox[], startY: number, endY: number, bottom: number): number {
  const blocked = boxes
    .map((b) => [b.y - LANE_CLEARANCE, b.y + b.height + LANE_CLEARANCE] as const)
    .sort((a, b) => a[0] - b[0])

  const free: [number, number][] = []
  let from = -TOP_ROOM + LANE_CLEARANCE
  for (const [lo, hi] of blocked) {
    if (lo >= from) free.push([from, lo])
    from = Math.max(from, hi)
  }
  free.push([from, Math.max(from, bottom + BOTTOM_ROOM - LANE_CLEARANCE)])

  const middle = (startY + endY) / 2
  const cost = (y: number) => Math.abs(y - startY) + Math.abs(y - endY) + Math.abs(y - middle) / 100
  const candidates = free.map(([lo, hi]) => Math.min(Math.max(middle, lo), hi))
  return candidates.reduce((best, y) => (cost(y) < cost(best) ? y : best))
}

export function layoutServiceMap(services: readonly string[], calls: readonly MapCall[]): MapLayout {
  const names = [...new Set([...services, ...calls.flatMap((c) => [c.from, c.to])])].sort(byName)
  const unique = new Map(
    calls.filter((c) => c.from !== c.to).map((c) => [`${c.from} ${c.to}`, c] as const),
  )
  const sortedCalls = [...unique.keys()].sort(byName).map((key) => unique.get(key)!)

  const callees = new Map<string, string[]>()
  for (const { from, to } of sortedCalls) callees.set(from, [...(callees.get(from) ?? []), to])

  const layerOf = layerServices(names, callees)
  const columns: string[][] = []
  for (const name of names) (columns[layerOf.get(name)!] ??= []).push(name)

  const rows = Math.max(0, ...columns.map((c) => c.length))
  const height = rows === 0 ? 0 : rows * NODE_HEIGHT + (rows - 1) * ROW_GAP

  const nodes: MapBox[] = []
  let x = 0
  columns.forEach((column, layer) => {
    const longest = Math.max(...column.map((name) => name.length))
    const width = Math.min(
      MAX_WIDTH,
      Math.max(MIN_WIDTH, Math.ceil(longest * CHAR_WIDTH + TEXT_PADDING)),
    )
    const columnHeight = column.length * NODE_HEIGHT + (column.length - 1) * ROW_GAP
    column.forEach((service, row) => {
      const y = (height - columnHeight) / 2 + row * (NODE_HEIGHT + ROW_GAP)
      nodes.push({ service, layer, x, y, width, height: NODE_HEIGHT })
    })
    x += width + COLUMN_GAP
  })
  const totalWidth = Math.max(0, x - COLUMN_GAP)

  const box = new Map(nodes.map((n) => [n.service, n]))
  const edges: MapPath[] = sortedCalls.map(({ from, to }) => {
    const source = box.get(from)!
    const target = box.get(to)!
    const startX = source.x + source.width
    const startY = source.y + source.height / 2
    const endX = target.x
    const endY = target.y + target.height / 2

    // Back into the same or an earlier column (a cycle): loop underneath.
    if (target.layer <= source.layer) {
      const under = round(height + BOTTOM_ROOM - LANE_CLEARANCE)
      const a = round(source.x + source.width / 2)
      const b = round(target.x + target.width / 2)
      const path = `M${a} ${round(source.y + source.height)} C${a} ${under} ${b} ${under} ${b} ${round(target.y + target.height)}`
      return { from, to, path }
    }

    const curve = (x1: number, y1: number, x2: number, y2: number) => {
      const mid = round((x1 + x2) / 2)
      return `C${mid} ${round(y1)} ${mid} ${round(y2)} ${round(x2)} ${round(y2)}`
    }

    if (target.layer - source.layer === 1) {
      return { from, to, path: `M${round(startX)} ${round(startY)} ${curve(startX, startY, endX, endY)}` }
    }

    const between = nodes.filter((n) => n.layer > source.layer && n.layer < target.layer)
    const lane = round(freeLane(between, startY, endY, height))
    const laneStart = Math.min(...between.map((n) => n.x))
    const laneEnd = Math.max(...between.map((n) => n.x + n.width))
    const path = [
      `M${round(startX)} ${round(startY)}`,
      curve(startX, startY, laneStart, lane),
      `L${round(laneEnd)} ${lane}`,
      curve(laneEnd, lane, endX, endY),
    ].join(' ')
    return { from, to, path, lane }
  })

  return {
    nodes,
    edges,
    viewBox: {
      x: -SIDE_ROOM,
      y: -TOP_ROOM,
      width: totalWidth + 2 * SIDE_ROOM,
      height: height + TOP_ROOM + BOTTOM_ROOM,
    },
  }
}
