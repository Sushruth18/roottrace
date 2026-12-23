import { useContext, useId, useState } from 'react'

import { Tile } from '@/components/incident/Tile'
import { StateNote } from '@/components/layout/Section'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { formatSummaryPreview } from '@/lib/evidenceFormat'
import {
  DRAWER_ID,
  OpenEvidenceContext,
  type SelectEvidence,
} from '@/lib/openEvidence'
import { useEvidenceList } from '@/lib/queries'
import { isPlainRowClick } from '@/lib/rowClick'
import { capitalize, humanize } from '@/lib/statusStyles'
import { formatIstWindow } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { HypothesisView, Service } from '@/types/api'

const ROLES = {
  supports: { label: 'Supports', className: 'font-bold text-ink' },
  contradicts: { label: 'Contradicts', className: 'font-bold text-critical-text' },
  both: { label: 'Supports, contradicts', className: 'font-bold text-critical-text' },
  uncited: { label: 'Not cited', className: 'text-ink-muted' },
} as const

/** Rows shown before "Show all". The drawer steps through the whole list, not this slice. */
const PREVIEW_ROWS = 12

interface EvidenceTileProps {
  investigationId: string
  /** Rank 1: the Role column says how each item bears on it. */
  answer: HypothesisView | undefined
  selectedService: Service | null
  /** The item open in the drawer. If its row is hidden, the list opens. */
  selectedEvidenceId?: string | null
  onSelectEvidence: SelectEvidence
  className?: string
}

export function EvidenceTile({
  investigationId,
  answer,
  selectedService,
  selectedEvidenceId = null,
  onSelectEvidence,
  className,
}: EvidenceTileProps) {
  const tableId = useId()
  const openId = useContext(OpenEvidenceContext)
  const [expanded, setExpanded] = useState(false)
  const [revealed, setRevealed] = useState<string | null>(null)
  const {
    data: items,
    isLoading,
    isError,
    error,
  } = useEvidenceList(
    investigationId,
    selectedService ? { service: selectedService } : undefined,
  )

  // Open the list once for each hidden item the drawer is opened on; a reader can still close it after.
  const hiddenSelection =
    items && selectedEvidenceId && items.findIndex((i) => i.id === selectedEvidenceId) >= PREVIEW_ROWS
      ? selectedEvidenceId
      : null
  if (hiddenSelection && revealed !== hiddenSelection) {
    setRevealed(hiddenSelection)
    setExpanded(true)
  }
  const collapsed = Boolean(items && items.length > PREVIEW_ROWS && !expanded)
  const shown = collapsed ? items?.slice(0, PREVIEW_ROWS) : items

  const count = items
    ? collapsed
      ? `Showing ${PREVIEW_ROWS} of ${items.length}`
      : `${items.length} ${items.length === 1 ? 'item' : 'items'}`
    : null

  const citationOf = (id: string) => {
    const supporting = answer?.supporting_evidence.find((c) => c.evidence_id === id)
    const contradicting = answer?.contradicting_evidence.find((c) => c.evidence_id === id)
    // The verifier can put one item on both sides; the drawer then opens on the contradiction.
    if (contradicting) {
      return { role: supporting ? ROLES.both : ROLES.contradicts, citation: contradicting }
    }
    if (supporting) return { role: ROLES.supports, citation: supporting }
    return { role: ROLES.uncited, citation: undefined }
  }

  return (
    <Tile
      title="Evidence"
      evidenceHeading
      className={className}
      meta={
        count ? (
          <>
            {count}
            {selectedService ? (
              <>
                {' '}
                for <span translate="no">{selectedService}</span>
              </>
            ) : null}
            . Select a row to open it.
          </>
        ) : null
      }
    >
      {isLoading ? (
        <StateNote>Loading evidence…</StateNote>
      ) : isError ? (
        <StateNote tone="critical">
          {error instanceof Error ? error.message : 'Evidence could not be loaded.'}
        </StateNote>
      ) : !items || items.length === 0 ? (
        <StateNote>No evidence matches this view.</StateNote>
      ) : (
        <>
          <Table id={tableId} scrollLabel="Evidence" className="font-stretch-[92%]">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>ID</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Service</TableHead>
                <TableHead>At (IST)</TableHead>
                <TableHead>Summary</TableHead>
                <TableHead>Role</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(shown ?? items).map((item) => {
                const { role, citation } = citationOf(item.id)
                const summary = formatSummaryPreview(item.summary)
                const isOpen = item.id === openId
                const open = (opener?: HTMLElement | null) =>
                  onSelectEvidence(
                    item.id,
                    citation?.verification ?? item.verification ?? undefined,
                    opener ?? undefined,
                  )
                return (
                  <TableRow
                    key={item.id}
                    onClick={(event) => {
                      // The row is not focusable; its ID button stands in as the opener.
                      if (isPlainRowClick(event)) open(event.currentTarget.querySelector('button'))
                    }}
                    className={cn(
                      'cursor-pointer has-[button:focus-visible]:bg-tile-2',
                      isOpen && 'bg-link-tint hover:bg-link-tint',
                    )}
                  >
                    <TableCell>
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        aria-controls={isOpen ? DRAWER_ID : undefined}
                        onClick={(event) => open(event.currentTarget)}
                        translate="no"
                        className="inline-flex h-6 items-center rounded-chip font-mono text-[13px] font-medium text-link underline underline-offset-3 transition-[background-color] duration-[120ms] hover:bg-link-tint"
                      >
                        {item.id}
                      </button>
                    </TableCell>
                    <TableCell className="text-ink">{capitalize(humanize(item.type))}</TableCell>
                    <TableCell translate="no" className="text-ink">
                      {item.service ?? '—'}
                    </TableCell>
                    <TableCell className="text-ink-muted">
                      {formatIstWindow(item.ts_start, item.ts_end)}
                    </TableCell>
                    <TableCell title={summary} className="w-full max-w-0 truncate text-ink">
                      {summary}
                    </TableCell>
                    <TableCell className={cn(role.className)}>{role.label}</TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
          {items.length > PREVIEW_ROWS ? (
            <Button
              type="button"
              variant="outline"
              className="mt-3"
              aria-controls={tableId}
              onClick={() => setExpanded((open) => !open)}
            >
              {expanded ? `Show first ${PREVIEW_ROWS} rows` : `Show all ${items.length} rows`}
            </Button>
          ) : null}
        </>
      )}
    </Tile>
  )
}
