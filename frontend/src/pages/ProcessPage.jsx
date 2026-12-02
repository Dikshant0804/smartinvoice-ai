import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowRight, Copy, ExternalLink, FileText, FileUp, Gavel, GitCompareArrows, ListChecks, Loader2, Play,
  ScanText, Sparkles, UploadCloud,
} from 'lucide-react'
import { api } from '../api'
import { Card, DecisionPill } from '../components/ui.jsx'
import { money, timeAgo } from '../format'

const PIPELINE = [
  { Icon: FileUp, name: 'Receive', text: 'Fingerprint & open' },
  { Icon: FileText, name: 'Read text', text: 'PyMuPDF text layer' },
  { Icon: ScanText, name: 'OCR', text: 'Only scanned pages' },
  { Icon: Sparkles, name: 'AI extract', text: 'Gemini → strict JSON' },
  { Icon: ListChecks, name: 'Validate', text: 'Fields & arithmetic' },
  { Icon: GitCompareArrows, name: 'Match', text: 'Vendor & PO balance' },
  { Icon: Copy, name: 'Duplicates', text: 'Hash, number, amount' },
  { Icon: Gavel, name: 'Decide', text: 'Approve / review / reject' },
]

function UploadZone() {
  const [drag, setDrag] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const input = useRef(null)
  const navigate = useNavigate()

  async function handle(file) {
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const { run_id } = await api.upload(file)
      navigate(`/runs/${run_id}`)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <div
      className={`dropzone ${drag ? 'drag' : ''}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => { e.preventDefault(); setDrag(false); handle(e.dataTransfer.files[0]) }}
      onClick={() => input.current?.click()}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === 'Enter' && input.current?.click()}
    >
      <input ref={input} type="file" accept=".pdf,.png,.jpg,.jpeg" hidden onChange={(e) => handle(e.target.files[0])} />
      <div className="dropzone-icon">{busy ? <Loader2 className="spin" size={26} /> : <UploadCloud size={26} />}</div>
      <div>
        <strong>{busy ? 'Uploading…' : 'Drop a vendor invoice here, or click to browse'}</strong>
        <p className="muted small">PDF (digital or scanned) or a photo of an invoice · up to 15 MB</p>
        {error && <p className="error small">{error}</p>}
      </div>
    </div>
  )
}

function ScenarioCard({ s, onRun, busy }) {
  const tone = s.expected === 'APPROVED' ? 'good' : s.expected === 'REJECTED' ? 'bad' : 'warn'
  return (
    <div className="scenario">
      <div className="scenario-top">
        <span className={`scenario-tag tone-${s.scenario.startsWith('Happy') ? 'good' : s.scenario.startsWith('Edge') ? 'accent' : 'muted'}`}>
          {s.scenario}
        </span>
        <span className={`expect expect-${tone}`}>expects {s.expected.replace('_', ' ').toLowerCase()}</span>
      </div>
      <h4>{s.title}</h4>
      <p className="muted small">{s.description}</p>
      <div className="scenario-actions">
        <button className="btn btn-primary btn-sm" onClick={() => onRun(s.id)} disabled={busy}>
          {busy ? <Loader2 size={14} className="spin" /> : <Play size={14} />} Run
        </button>
        <a className="btn btn-ghost btn-sm" href={api.sampleFileUrl(s.id)} target="_blank" rel="noreferrer">
          <ExternalLink size={14} /> View PDF
        </a>
      </div>
    </div>
  )
}

export default function ProcessPage() {
  const [samples, setSamples] = useState([])
  const [recent, setRecent] = useState([])
  const [busy, setBusy] = useState(null)
  const navigate = useNavigate()

  useEffect(() => {
    api.samples().then(setSamples).catch(() => {})
    api.runs().then((r) => setRecent(r.slice(0, 6))).catch(() => {})
  }, [])

  async function runSample(id) {
    setBusy(id)
    try {
      const { run_id } = await api.runSample(id)
      navigate(`/runs/${run_id}`)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Process an invoice</h1>
          <p className="muted">From PDF to a reasoned payment decision. Every stage is visible while it runs.</p>
        </div>
      </header>

      <div className="process-grid">
        <div className="stack">
          <UploadZone />
          <div className="pipeline-strip">
            {PIPELINE.map(({ Icon, name, text }, i) => (
              <div className="pipe-step" key={name}>
                <div className="pipe-icon"><Icon size={16} /></div>
                <div className="pipe-name">{i + 1}. {name}</div>
                <div className="pipe-text">{text}</div>
              </div>
            ))}
          </div>
        </div>

        <Card title="Recent runs" actions={<Link className="link small" to="/dashboard">All runs <ArrowRight size={13} /></Link>} pad={false}>
          {recent.length === 0 && <p className="muted small pad">No invoices processed yet. Run a scenario below.</p>}
          <ul className="recent">
            {recent.map((r) => (
              <li key={r.id}>
                <Link to={`/runs/${r.id}`}>
                  <div className="recent-main">
                    <span className="recent-title">{r.vendor_name || r.filename}</span>
                    <span className="muted small">
                      {r.invoice_number || 'no invoice #'} · {money(r.total, r.currency)} · {timeAgo(r.created_at)}
                    </span>
                  </div>
                  <DecisionPill status={r.final_status} running={r.status === 'running' || r.status === 'queued'} small reviewed={!!r.review} />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <section>
        <div className="section-head">
          <h2>Prepared scenarios</h2>
          <p className="muted small">
            Realistic test invoices: a happy path and the edge cases the process is designed for. Run them in order.
            Duplicate and split-billing scenarios depend on earlier runs.
          </p>
        </div>
        <div className="scenario-grid">
          {samples.map((s) => <ScenarioCard key={s.id} s={s} onRun={runSample} busy={busy === s.id} />)}
        </div>
      </section>
    </div>
  )
}
