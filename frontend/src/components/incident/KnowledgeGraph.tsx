import type { PastCase } from '@/lib/knowledge'
import type { CodeFixResponse, CodeResponse } from '@/types/codefix'

interface Node {
  id: string
  x: number
  y: number
  kind: string
  value: string
  note?: string
  strong?: boolean
  href?: string
}

const WIDTH = 220
const HEIGHT = 66
const COLUMN = [5, 300, 595]

const short = (text: string, max = 25) => (text.length > max ? `${text.slice(0, max - 1)}…` : text)

const PROOF: Record<CodeFixResponse['status'], string> = {
  drafted: 'Waiting for approval',
  testing: 'Tests running',
  proven: 'Proven by tests',
  rejected: 'Rejected',
  refused: 'No draft accepted',
  not_proven: 'Not proven',
}

interface Props {
  incidentId: string
  code: CodeResponse
  fix: CodeFixResponse | null
  cases: PastCase[]
}

export function KnowledgeGraph({ incidentId, code, fix, cases }: Props) {
  const { location, trigger, change, service } = code
  const incidents = cases.slice(0, 2)
  const nodes: Node[] = [
    { id: 'now', x: COLUMN[1], y: 10, kind: 'This incident', value: incidentId, strong: true },
    ...incidents.map((c, i): Node => ({
      id: c.incidentId,
      x: COLUMN[i === 0 ? 0 : 2],
      y: 10,
      kind: c.match === 'same' ? 'Seen before' : 'Similar',
      value: c.incidentId,
      note: 'fix proven',
      href: `/incidents/${c.incidentId}?tab=code-fix`,
    })),
  ]
  const edges: [string, string, string][] = incidents.map((c) => [
    c.incidentId,
    'now',
    c.match === 'same' ? 'same failure' : 'similar',
  ])
  if (trigger) {
    nodes.push({
      id: 'trigger', x: COLUMN[0], y: 140, kind: 'Trigger',
      value: `${trigger.field} is ${trigger.shown_as}`,
      note: `${trigger.failing_with_value} of ${trigger.failing_total} failures`,
    })
    edges.push(['now', 'trigger', 'set off by'])
  }
  if (location) {
    nodes.push({
      id: 'code', x: COLUMN[1], y: 140, kind: 'Code', strong: true,
      value: `${location.path.split('/').pop()}:${location.line}`,
      note: `${location.function}()`,
    })
    nodes.push({
      id: 'error', x: COLUMN[1], y: 270, kind: 'Exception',
      value: location.error.split(':')[0],
      note: service ? `in ${service}` : undefined,
    })
    edges.push(['now', 'code', 'fails at'], ['code', 'error', 'raises'])
    if (trigger) edges.push(['trigger', 'code', 'reaches'])
  }
  if (change) {
    nodes.push({
      id: 'release', x: COLUMN[2], y: 140, kind: 'Release',
      value: change.new_commit.slice(0, 7),
      note: change.message ?? undefined,
    })
    if (location) edges.push(['release', 'code', 'changed'])
  }
  if (fix && location) {
    nodes.push({
      id: 'fix', x: COLUMN[2], y: 270, kind: 'Fix (AI draft)',
      value: '1 change, 1 new test',
      note: PROOF[fix.status],
    })
    edges.push(['fix', 'code', 'changes'])
  }
  const at = new Map(nodes.map((n) => [n.id, n]))

  return (
    <div className="overflow-x-auto">
      <svg
        viewBox="0 0 820 346"
        className="h-auto w-full min-w-[40rem]"
        role="img"
        aria-label={`Knowledge graph of ${incidentId}: ${nodes.map((n) => `${n.kind} ${n.value}`).join(', ')}`}
      >
        {edges.map(([from, to, label]) => {
          const a = at.get(from)!
          const b = at.get(to)!
          const level = a.y === b.y
          const down = a.y < b.y
          const left = a.x < b.x
          const x1 = level ? a.x + (left ? WIDTH : 0) : a.x + WIDTH / 2
          const y1 = level ? a.y + HEIGHT / 2 : a.y + (down ? HEIGHT : 0)
          const x2 = level ? b.x + (left ? 0 : WIDTH) : b.x + WIDTH / 2
          const y2 = level ? b.y + HEIGHT / 2 : b.y + (down ? 0 : HEIGHT)
          return (
            <g key={`${from}-${to}`}>
              <line x1={x1} y1={y1} x2={x2} y2={y2} className="stroke-ink" strokeWidth={1.5} />
              <circle cx={x2} cy={y2} r={4} className="fill-ink" />
              <text
                x={(x1 + x2) / 2}
                y={(y1 + y2) / 2 - 5}
                textAnchor="middle"
                className="fill-ink stroke-tile text-[12px]"
                strokeWidth={4}
                paintOrder="stroke"
              >
                {label}
              </text>
            </g>
          )
        })}
        {nodes.map((n) => {
          const box = (
            <g>
              <title>{[n.kind, n.value, n.note].filter(Boolean).join(' · ')}</title>
              <rect
                x={n.x} y={n.y} width={WIDTH} height={HEIGHT} rx={10}
                className="fill-tile stroke-ink"
                strokeWidth={n.strong ? 3 : 1}
              />
              <text x={n.x + 12} y={n.y + 18} className="fill-ink text-[12px]">{n.kind}</text>
              <text x={n.x + 12} y={n.y + 39} className="fill-ink text-[15px] font-bold">
                {short(n.value)}
              </text>
              {n.note && (
                <text x={n.x + 12} y={n.y + 56} className="fill-ink text-[12px]">{short(n.note, 32)}</text>
              )}
            </g>
          )
          return n.href ? (
            <a key={n.id} href={n.href}>{box}</a>
          ) : (
            <g key={n.id}>{box}</g>
          )
        })}
      </svg>
    </div>
  )
}
