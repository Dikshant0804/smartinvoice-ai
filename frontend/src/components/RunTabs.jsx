import { useState } from 'react'
import { BadgeCheck, CircleHelp } from 'lucide-react'
import { api } from '../api'
import { Empty, ResultIcon, SeverityTag } from './ui.jsx'
import { dateTime, day, money } from '../format'

const FIELDS = [
  ['vendor_name', 'Vendor', true],
  ['vendor_tax_id', 'Vendor tax ID'],
  ['invoice_number', 'Invoice number', true],
  ['invoice_date', 'Invoice date', true],
  ['due_date', 'Due date'],
  ['po_number', 'PO reference'],
  ['currency', 'Currency'],
  ['payment_terms', 'Payment terms'],
]

function Grounded({ g }) {
  if (!g) return null
  return g.grounded
    ? <span className="ground ok" title="Value found verbatim in the document text"><BadgeCheck size={13} /> verified in source</span>
    : <span className="ground bad" title="Value not found in the document - possible misread or hallucination"><CircleHelp size={13} /> not found in source</span>
}

function ExtractedData({ run }) {
  const f = run.fields
  if (!f) return <Empty title="Nothing extracted yet" />
  const cur = f.currency || 'USD'
  const grounding = Object.fromEntries((run.extraction?.grounding || []).map((g) => [g.field, g]))
  const lineSum = f.line_items.reduce((a, li) => a + (li.amount || 0), 0)
  return (
    <div className="extracted">
      <div className="field-grid">
        {FIELDS.map(([k, label, required]) => (
          <div className="field" key={k}>
            <div className="field-label">{label}</div>
            <div className="field-value">
              {f[k] ? (k.endsWith('date') ? `${day(f[k])}` : f[k])
                : required ? <span className="missing">Missing</span> : <span className="muted">—</span>}
              <Grounded g={grounding[k]} />
            </div>
          </div>
        ))}
      </div>

      <table className="table line-items">
        <thead>
          <tr><th>#</th><th>Description</th><th className="r">Qty</th><th className="r">Unit price</th><th className="r">Amount</th><th className="r">Qty × price</th></tr>
        </thead>
        <tbody>
          {f.line_items.length === 0 && <tr><td colSpan={6} className="muted">Not itemised</td></tr>}
          {f.line_items.map((li, i) => {
            const calc = li.quantity != null && li.unit_price != null ? li.quantity * li.unit_price : null
            const ok = calc == null || li.amount == null || Math.abs(calc - li.amount) <= 0.02
            return (
              <tr key={i}>
                <td className="muted">{i + 1}</td>
                <td>{li.description}</td>
                <td className="r num">{li.quantity ?? '—'}</td>
                <td className="r num">{money(li.unit_price, cur)}</td>
                <td className="r num">{money(li.amount, cur)}</td>
                <td className={`r num ${ok ? 'ok-ink' : 'bad-ink'}`}>{calc == null ? '—' : ok ? '✓' : money(calc, cur)}</td>
              </tr>
            )
          })}
        </tbody>
        <tfoot>
          <tr><td colSpan={4} className="r muted">Sum of lines</td><td className="r num">{money(lineSum, cur)}</td><td /></tr>
          <tr><td colSpan={4} className="r">Subtotal <Grounded g={grounding.subtotal} /></td><td className="r num">{money(f.subtotal, cur)}</td><td /></tr>
          <tr><td colSpan={4} className="r">Tax{f.tax_rate ? ` (${f.tax_rate}%)` : ''}{f.tax_inclusive ? ' · included in prices' : ''}</td><td className="r num">{money(f.tax_amount ?? 0, cur)}</td><td /></tr>
          <tr className="total-row"><td colSpan={4} className="r">Total <Grounded g={grounding.total} /></td><td className="r num">{money(f.total, cur)}</td><td /></tr>
        </tfoot>
      </table>
      {run.derived?.net_amount != null && (
        <p className="muted small">
          Amount compared with the PO: <strong>{money(run.derived.net_amount, cur)}</strong> (pre-tax, from {run.derived.net_basis}). POs are raised net of tax.
        </p>
      )}
    </div>
  )
}

const STAGE_ORDER = ['ocr', 'structure', 'validate', 'match', 'duplicates']
const STAGE_NAME = { ocr: 'OCR', structure: 'AI extraction', validate: 'Validation', match: 'Vendor & PO', duplicates: 'Duplicates' }

function Checks({ run }) {
  if (!run.checks.length) return <Empty title="No checks have run yet" />
  return (
    <div className="checks">
      {STAGE_ORDER.map((sid) => {
        const list = run.checks.filter((c) => c.stage === sid)
        if (!list.length) return null
        return (
          <div key={sid} className="check-group">
            <div className="check-group-title">{STAGE_NAME[sid]}</div>
            {list.map((c, i) => (
              <div key={i} className={`check-row check-${c.result}`}>
                <ResultIcon result={c.result} />
                <div>
                  <div className="check-row-head"><strong>{c.label}</strong> <SeverityTag check={c} /></div>
                  <div className="small text-2">{c.message}</div>
                </div>
              </div>
            ))}
          </div>
        )
      })}
    </div>
  )
}

function PoMatch({ run }) {
  const m = run.po_match || {}
  const po = m.po
  const cur = run.currency || 'USD'
  if (!po) {
    return (
      <Empty title="No purchase order matched">
        {m.candidates?.length ? `Candidates: ${m.candidates.join(', ')}` : 'The invoice did not reference a PO and none could be inferred.'}
      </Empty>
    )
  }
  const before = m.billed_before ?? po.billed_amount
  const net = m.net ?? run.derived?.net_amount ?? 0
  const tol = m.tolerance ?? 0
  const scale = Math.max(po.po_amount + tol, before + net) * 1.04
  const w = (v) => `${Math.max(0, (v / scale) * 100)}%`
  const withinPo = Math.max(0, Math.min(net, po.po_amount - before))
  const over = Math.max(0, before + net - po.po_amount)
  return (
    <div className="po-match">
      <div className="po-head">
        <div>
          <div className="po-number">{po.po_number} {m.method === 'inferred' && <span className="tag tag-info">inferred</span>}</div>
          <div className="muted small">{po.vendor_name} · {po.description} · buyer {po.buyer} · issued {day(po.issued_date)}</div>
        </div>
        <span className={`tag ${po.status === 'open' ? 'tag-good' : 'tag-muted'}`}>{po.status}</span>
      </div>

      <div className="po-bar" role="img" aria-label="PO consumption">
        <div className="seg seg-before" style={{ width: w(before) }} title={`Already billed ${money(before, cur)}`} />
        <div className="seg seg-this" style={{ width: w(withinPo) }} title={`This invoice ${money(net, cur)}`} />
        <div className="seg seg-over" style={{ width: w(over) }} title={`Over PO by ${money(over, cur)}`} />
        <div className="po-limit" style={{ left: w(po.po_amount) }}><span>PO {money(po.po_amount, cur)}</span></div>
        {tol > 0 && <div className="po-tol" style={{ left: w(po.po_amount), width: w(tol) }} title={`Tolerance ${money(tol, cur)}`} />}
      </div>
      <div className="legend small">
        <span><i className="sw sw-before" /> Billed earlier</span>
        <span><i className="sw sw-this" /> This invoice</span>
        <span><i className="sw sw-over" /> Over the PO</span>
        <span><i className="sw sw-tol" /> Tolerance band</span>
      </div>

      <table className="table compare">
        <tbody>
          <tr><td>PO amount (net of tax)</td><td className="r num">{money(po.po_amount, cur)}</td></tr>
          <tr><td>Already billed on {po.invoices?.length || 0} earlier invoice(s)</td><td className="r num">{money(before, cur)}</td></tr>
          <tr><td>This invoice (pre-tax)</td><td className="r num">{money(net, cur)}</td></tr>
          <tr className="total-row"><td>Cumulative billed</td><td className="r num">{money(before + net, cur)}</td></tr>
          <tr><td>{over > 0 ? 'Over the PO by' : 'Left open on the PO after this invoice'}</td>
            <td className={`r num ${over > tol ? 'bad-ink' : over > 0 ? 'warn-ink' : ''}`}>{money(over > 0 ? over : po.po_amount - before - net, cur)}</td></tr>
          <tr><td>Tolerance (lower of % and absolute cap)</td><td className="r num">{money(tol, cur)}</td></tr>
        </tbody>
      </table>
      {po.invoices?.length > 0 && (
        <p className="muted small">Earlier invoices on this PO: {po.invoices.map((i) => `${i.invoice_number} (${money(i.amount, cur)})`).join(', ')}</p>
      )}
    </div>
  )
}

function DocumentView({ run }) {
  const isPdf = run.file_path?.endsWith('.pdf')
  return isPdf
    ? <iframe className="doc-frame" src={api.fileUrl(run.id)} title="Invoice document" />
    : <img className="doc-img" src={api.fileUrl(run.id)} alt="Invoice" />
}

function RawText({ run }) {
  const ex = run.extraction || {}
  return (
    <div>
      <p className="muted small">
        Exactly what the AI step received: {ex.path === 'ocr' ? 'OCR output from the scanned image' : 'the PDF text layer'}, rebuilt into
        reading-order lines (wide gaps between columns kept as spaces so table rows stay intact).
      </p>
      <pre className="raw">{run.raw_text || 'No text extracted.'}</pre>
    </div>
  )
}

function Audit({ run }) {
  return (
    <ul className="audit">
      {run.audit.map((a, i) => (
        <li key={i}>
          <span className="muted small num">{dateTime(a.at)}</span>
          <span className={`tag ${a.actor === 'human' ? 'tag-info' : 'tag-muted'}`}>{a.actor}</span>
          <span>{a.event}</span>
        </li>
      ))}
    </ul>
  )
}

export default function RunTabs({ run }) {
  const [tab, setTab] = useState('extracted')
  const tabs = [
    ['extracted', 'Extracted data'],
    ['checks', `Checks (${run.checks.length})`],
    ['po', 'PO match'],
    ['document', 'Document'],
    ['raw', 'Raw text'],
    ['audit', 'Audit trail'],
  ]
  return (
    <section className="card">
      <div className="tabs" role="tablist">
        {tabs.map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>
      <div className="card-body">
        {tab === 'extracted' && <ExtractedData run={run} />}
        {tab === 'checks' && <Checks run={run} />}
        {tab === 'po' && <PoMatch run={run} />}
        {tab === 'document' && <DocumentView run={run} />}
        {tab === 'raw' && <RawText run={run} />}
        {tab === 'audit' && <Audit run={run} />}
      </div>
    </section>
  )
}
