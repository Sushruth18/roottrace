import { useContext, useId, useState } from 'react'

import { StateNote } from '@/components/layout/Section'
import { Band, StreetColumn } from '@/components/street/Band'
import {
  StreetTable,
  StreetTableBody,
  StreetTableCell,
  StreetTableHead,
  StreetTableHeader,
  StreetTableRow,
} from '@/components/street/StreetTable'
import { Button } from '@/components/ui/button'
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
  contradicts: { label: 'Against', className: 'font-bold text-critical-text' },
  both: { label: 'Supports, against', className: 'font-bold text-critical-text' },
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
}

/** All the evidence of the run, on its own band. */
export function EvidenceTile({
  investigationId,
  answer,
  selectedService,
  selectedEvidenceId = null,
  onSelectEvidence,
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
    <Band as="section" tone="paper" aria-label="All the evidence">
      <StreetColumn className="pt-14 pb-15 max-[901px]:pt-11 max-[901px]:pb-12">
        <div className="mb-5.5 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2">
          {/* Focus lands here when the drawer's opener has left the page. */}
          <h2 data-evidence-heading className="type-street-heading">
            All the evidence
          </h2>
          {count ? (
            <p className="text-base">
              {count}
              {selectedService ? (
                <>
                  {' '}
                  for <span translate="no">{selectedService}</span>
                </>
              ) : null}
              . Select a row to open it.
            </p>
          ) : null}
        </div>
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
            <StreetTable id={tableId} scrollLabel="Evidence">
              <StreetTableHeader>
                <StreetTableRow className="hover:bg-transparent">
                  <StreetTableHead>ID</StreetTableHead>
                  <StreetTableHead>Type</StreetTableHead>
                  <StreetTableHead>Service</StreetTableHead>
                  <StreetTableHead>At (IST)</StreetTableHead>
                  <StreetTableHead>Summary</StreetTableHead>
                  <StreetTableHead>Role</StreetTableHead>
                </StreetTableRow>
              </StreetTableHeader>
              <StreetTableBody>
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
                    <StreetTableRow
                      key={item.id}
                      onClick={(event) => {
                        // The row is not focusable; its ID button stands in as the opener.
                        if (isPlainRowClick(event)) open(event.currentTarget.querySelector('button'))
                      }}
                      className={cn(
                        'cursor-pointer has-[button:focus-visible]:bg-current/5',
                        isOpen && 'bg-link-tint hover:bg-link-tint',
                      )}
                    >
                      <StreetTableCell className="whitespace-nowrap">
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
                      </StreetTableCell>
                      <StreetTableCell className="whitespace-nowrap text-ink">{capitalize(humanize(item.type))}</StreetTableCell>
                      <StreetTableCell translate="no" className="font-bold text-ink">
                        {item.service ?? '—'}
                      </StreetTableCell>
                      <StreetTableCell className="whitespace-nowrap text-ink-muted">
                        {formatIstWindow(item.ts_start, item.ts_end)}
                      </StreetTableCell>
                      <StreetTableCell title={summary} className="w-full max-w-0 truncate text-ink max-md:order-1 max-md:col-span-full max-md:max-w-none max-md:whitespace-normal">
                        {summary}
                      </StreetTableCell>
                      <StreetTableCell className={cn('whitespace-nowrap', role.className)}>{role.label}</StreetTableCell>
                    </StreetTableRow>
                  )
                })}
              </StreetTableBody>
            </StreetTable>
            {items.length > PREVIEW_ROWS ? (
              <Button
                type="button"
                variant="line"
                size="street"
                className="mt-5"
                aria-controls={tableId}
                onClick={() => setExpanded((open) => !open)}
              >
                {expanded ? `Show first ${PREVIEW_ROWS} rows` : `Show all ${items.length} rows`}
              </Button>
            ) : null}
          </>
        )}
      </StreetColumn>
    </Band>
  )
}
