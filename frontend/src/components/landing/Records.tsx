import { useId, useState } from 'react'
import { Link } from 'react-router'

import { appLink, RECORDS, type StoredRecord } from '@/landing/facts'
import { INC30 } from '@/landing/inc0030'
import { isInTheApp } from '@/landing/inApp'
import { formatIstDate, formatIstWindow, ZONE_LABEL } from '@/lib/time'

const when = ({ from, to }: StoredRecord) => `${formatIstDate(from)}, ${formatIstWindow(from, to)} ${ZONE_LABEL}`

/**
 * One claim and, once opened, the record behind it. The record is in the page itself, so it opens with the
 * backend off. Opening also asks the backend, once, whether this incident is there: only then is there a link.
 */
function RecordCard({ record }: { record: StoredRecord }) {
  const [open, setOpen] = useState(false)
  const [inTheApp, setInTheApp] = useState(false)
  const bodyId = useId()

  const toggle = () => {
    setOpen(!open)
    if (!open && !inTheApp) void isInTheApp().then(setInTheApp)
  }

  const facts = [
    ['Evidence', record.id],
    ['Incident', INC30.incident.id.value],
    ['Time', when(record)],
    ['Service', record.service],
  ]
  return (
    <li className="land-record">
      <button type="button" className="land-record-face" aria-expanded={open} aria-controls={bodyId} onClick={toggle}>
        <span className="block font-mono text-[14px] font-medium">{record.name}</span>{' '}
        <span className="land-record-text block pt-1.5 text-[19px] leading-[1.35] font-bold">{record.says}</span>{' '}
        <span className="land-link mt-auto block pt-3 text-[16px]">{open ? 'Close the record' : 'Open the record'}</span>
      </button>
      <div id={bodyId} className="land-record-body" hidden={!open}>
        <dl className="land-record-facts">
          {facts.map(([term, value]) => (
            <div key={term} className="contents">
              <dt>{term}</dt>
              <dd className="font-mono text-[14px]">{value}</dd>
            </div>
          ))}
        </dl>
        <div translate="no" className="land-record-stored">
          <p>{record.text}</p>
          {record.values.map((value) => (
            <p key={value}>{value}</p>
          ))}
        </div>
        {inTheApp ? (
          <Link to={appLink(record)} className="land-link mt-3 inline-block text-[16px] font-bold">
            Open it in the app
          </Link>
        ) : null}
      </div>
    </li>
  )
}

export function Records() {
  return (
    <section className="land-on-dark bg-(--rt-land-deep)">
      <div className="land-col pt-[88px] pb-24">
        <div className="land-records-head">
          <h2 className="land-title">How do we know?</h2>
          <p className="text-[20px]">
            AI can make things up. So every point has to link to a real record that you can open. No record, and it
            doesn’t count.
          </p>
        </div>
        <ul className="land-records">
          {RECORDS.map((record) => (
            <RecordCard key={record.name} record={record} />
          ))}
        </ul>
      </div>
    </section>
  )
}
