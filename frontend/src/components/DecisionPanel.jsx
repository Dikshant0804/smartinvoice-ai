import { useState } from 'react'
import { Check, ClipboardCopy, Loader2, Mail, ThumbsDown, ThumbsUp, UserCheck } from 'lucide-react'
import { api } from '../api'
import { DECISION } from './ui.jsx'
import { dateTime, money, pct } from '../format'

function Progress({ run }) {
  const done = run.stages.filter((s) => !['pending', 'running'].includes(s.status)).length
  const current = run.stages.find((s) => s.status === 'running')
  return (
    <div className="decision decision-pending">
      <div className="decision-head"><Loader2 size={20} className="spin" /> Processing…</div>
      <p className="decision-headline">{current ? `Stage ${done + 1} of ${run.stages.length}: ${current.label}` : 'Queued'}</p>
      <div className="progress"><div style={{ width: `${(done / run.stages.length) * 100}%` }} /></div>
      <p className="muted small">The decision appears here as soon as all checks have run.</p>
    </div>
  )
}

function VendorMessage({ msg }) {
  const [copied, setCopied] = useState(false)
  const [open, setOpen] = useState(false)
  if (!msg) return null
  const text = `Subject: ${msg.subject}\n\n${msg.body}`
  return (
    <div className="panel-block">
      <div className="block-head">
        <h4><Mail size={15} /> Draft message to vendor</h4>
        <div className="row-gap">
          <button className="btn btn-ghost btn-xs" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</button>
          <button className="btn btn-ghost btn-xs" onClick={() => {
            navigator.clipboard?.writeText(text)
            setCopied(true)
            setTimeout(() => setCopied(false), 1500)
          }}>
            {copied ? <Check size={13} /> : <ClipboardCopy size={13} />} {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      </div>
      <div className="email-meta small"><span className="muted">To</span> {msg.to || 'vendor contact on file'}</div>
      <div className="email-meta small"><span className="muted">Subject</span> {msg.subject}</div>
      {open && <pre className="email-body">{msg.body}</pre>}
    </div>
  )
}

function ReviewBox({ run, onReviewed }) {
  const [note, setNote] = useState('')
  const [reviewer, setReviewer] = useState('')
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)

  if (run.review) {
    const r = run.review
    return (
      <div className={`panel-block review-done review-${r.action}`}>
        <h4><UserCheck size={15} /> Human decision</h4>
        <p className="small">
          <strong>{r.action === 'approve' ? 'Approved' : 'Rejected'}</strong> by {r.reviewer} · {dateTime(r.at)}
        </p>
        {r.note && <p className="small quote">“{r.note}”</p>}
      </div>
    )
  }
  if (run.final_status !== 'NEEDS_REVIEW') return null

  async function submit(action) {
    setBusy(action)
    setError(null)
    try {
      onReviewed(await api.review(run.id, { action, note, reviewer }))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="panel-block review-box">
      <h4><UserCheck size={15} /> Your decision</h4>
      <p className="muted small">The process stopped short of paying. Record what you decided and why. It goes into the audit trail.</p>
      <input className="input" placeholder="Your name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
      <textarea className="input" rows={2} placeholder="Note, e.g. buyer approved change order CO-17"
        value={note} onChange={(e) => setNote(e.target.value)} />
      {error && <p className="error small">{error}</p>}
      <div className="row-gap">
        <button className="btn btn-good" disabled={!!busy} onClick={() => submit('approve')}>
          {busy === 'approve' ? <Loader2 size={14} className="spin" /> : <ThumbsUp size={14} />} Approve for payment
        </button>
        <button className="btn btn-bad-ghost" disabled={!!busy} onClick={() => submit('reject')}>
          {busy === 'reject' ? <Loader2 size={14} className="spin" /> : <ThumbsDown size={14} />} Reject
        </button>
      </div>
    </div>
  )
}

export default function DecisionPanel({ run, onReviewed }) {
  const d = run.decision
  if (!d || (run.status !== 'completed' && run.status !== 'error')) return <Progress run={run} />
  const meta = DECISION[d.status]
  const { Icon } = meta
  const f = run.fields || {}
  const po = run.po_match?.po
  const ex = run.extraction || {}
  return (
    <div className="decision-wrap">
      <div className={`decision decision-${meta.tone}`}>
        <div className="decision-head"><Icon size={22} /> {d.label}</div>
        <p className="decision-headline">{d.headline}</p>
        <dl className="facts">
          <div><dt>Vendor</dt><dd>{run.vendor?.vendor_name || f.vendor_name || '—'}</dd></div>
          <div><dt>Invoice #</dt><dd>{f.invoice_number || <span className="missing">missing</span>}</dd></div>
          <div><dt>Amount</dt><dd className="num">{money(run.total, run.currency)}</dd></div>
          <div><dt>PO</dt><dd>{po ? `${po.po_number}${run.po_match.method === 'inferred' ? ' (inferred)' : ''}` : '—'}</dd></div>
          <div><dt>Read via</dt><dd>{ex.path === 'ocr' ? 'OCR' : ex.path === 'hybrid' ? 'Text + OCR' : ex.path ? 'Text layer' : '—'}{ex.engine ? ` · ${ex.engine.startsWith('gemini') ? 'Gemini' : 'Rules'}` : ''}</dd></div>
          <div><dt>Extraction confidence</dt><dd>{d.extraction_confidence !== undefined ? pct(d.extraction_confidence) : '—'}</dd></div>
        </dl>
      </div>

      {d.reasons?.length > 0 && (
        <div className="panel-block">
          <h4>{d.status === 'APPROVED' ? 'Why it was approved' : 'Why'}</h4>
          <ul className="reasons">
            {d.reasons.map((r, i) => <li key={i}>{r}</li>)}
          </ul>
          {d.notes?.length > 0 && (
            <ul className="reasons notes">{d.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
          )}
        </div>
      )}

      {d.next_actions?.length > 0 && (
        <div className="panel-block">
          <h4>Next actions</h4>
          <ol className="actions">{d.next_actions.map((a, i) => <li key={i}>{a}</li>)}</ol>
        </div>
      )}

      <ReviewBox run={run} onReviewed={onReviewed} />
      {run.review?.action !== 'approve' && <VendorMessage msg={d.vendor_message} />}
      {run.error && <div className="panel-block"><h4>Error</h4><pre className="email-body">{run.error}</pre></div>}
    </div>
  )
}
