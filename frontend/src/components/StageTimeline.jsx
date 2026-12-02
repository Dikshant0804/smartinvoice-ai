import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { ResultIcon, SeverityTag, StageIcon } from './ui.jsx'
import { duration } from '../format'

function Value({ v }) {
  if (v === null || v === undefined || v === '') return <span className="muted">—</span>
  if (typeof v === 'boolean') return <span>{v ? 'yes' : 'no'}</span>
  if (typeof v === 'number') return <span className="num">{Number.isInteger(v) ? v : v.toFixed(3)}</span>
  if (typeof v === 'string') return <span className="break">{v}</span>
  if (Array.isArray(v) && v.length && typeof v[0] === 'object') {
    const cols = Object.keys(v[0])
    return (
      <table className="mini-table">
        <thead><tr>{cols.map((c) => <th key={c}>{c.replace(/_/g, ' ')}</th>)}</tr></thead>
        <tbody>
          {v.map((row, i) => (
            <tr key={i}>{cols.map((c) => <td key={c}><Value v={row[c]} /></td>)}</tr>
          ))}
        </tbody>
      </table>
    )
  }
  if (Array.isArray(v)) return <span>{v.length ? v.join(', ') : '—'}</span>
  return <code className="break">{JSON.stringify(v)}</code>
}

function Details({ details }) {
  const entries = Object.entries(details || {})
  if (!entries.length) return null
  return (
    <dl className="kv">
      {entries.map(([k, v]) => (
        <div key={k} className="kv-row">
          <dt>{k.replace(/_/g, ' ')}</dt>
          <dd><Value v={v} /></dd>
        </div>
      ))}
    </dl>
  )
}

function StageRow({ stage, checks, index }) {
  const [open, setOpen] = useState(false)
  const active = stage.status === 'running'
  const done = !['pending', 'running'].includes(stage.status)
  const hasDetails = Object.keys(stage.details || {}).length > 0
  return (
    <li className={`stage stage-${stage.status}`}>
      <div className="stage-rail">
        <StageIcon status={stage.status} size={20} />
      </div>
      <div className="stage-body">
        <div className="stage-head">
          <span className="stage-index">{index + 1}</span>
          <span className="stage-label">{stage.label}</span>
          {stage.status === 'skipped' && <span className="tag tag-muted">skipped</span>}
          <span className="stage-time">{done ? duration(stage.duration_ms) : active ? 'running…' : ''}</span>
        </div>
        {(!done || !stage.summary) && <p className="stage-desc">{stage.description}</p>}
        {stage.summary && <p className="stage-summary">{stage.summary}</p>}
        {checks.length > 0 && (
          <ul className="stage-checks">
            {checks.map((c, i) => (
              <li key={i} className={`check-line check-${c.result}`}>
                <ResultIcon result={c.result} size={14} />
                <span className="check-label">{c.label}</span>
                {c.result !== 'pass' && <span className="check-msg">{c.message}</span>}
                <SeverityTag check={c} />
              </li>
            ))}
          </ul>
        )}
        {done && hasDetails && (
          <button className="link-btn" onClick={() => setOpen(!open)}>
            {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />} {open ? 'Hide' : 'Show'} stage details
          </button>
        )}
        {open && <Details details={stage.details} />}
      </div>
    </li>
  )
}

export default function StageTimeline({ run }) {
  return (
    <ol className="timeline">
      {run.stages.map((s, i) => (
        <StageRow key={s.id} index={i} stage={s} checks={run.checks.filter((c) => c.stage === s.id)} />
      ))}
    </ol>
  )
}
