import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Inbox, Search } from 'lucide-react'
import { api } from '../api'
import { Card, DECISION, DecisionPill, Empty, PathBadge } from '../components/ui.jsx'
import { compactMoney, dateTime, duration, money, pct } from '../format'

const SERIES_1 = '#257de0'
const STATUS_ORDER = ['APPROVED', 'NEEDS_REVIEW', 'REJECTED']

function Kpi({ label, value, sub }) {
  return (
    <div className="kpi">
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  )
}

function OutcomeMix({ stats }) {
  const total = stats.total || 1
  const rows = [
    { key: 'APPROVED', count: stats.approved, value: stats.value_approved },
    { key: 'NEEDS_REVIEW', count: stats.needs_review, value: stats.value_held },
    { key: 'REJECTED', count: stats.rejected, value: stats.value_blocked },
  ]
  return (
    <div>
      <div className="mix-bar" role="img" aria-label="Outcome mix">
        {rows.filter((r) => r.count > 0).map((r) => (
          <div key={r.key} className={`mix-seg mix-${DECISION[r.key].tone}`} style={{ flexGrow: r.count }}
            title={`${DECISION[r.key].long}: ${r.count}`} />
        ))}
      </div>
      <table className="table mix-table">
        <tbody>
          {rows.map((r) => {
            const { Icon, tone, long } = DECISION[r.key]
            return (
              <tr key={r.key}>
                <td><span className={`mix-label tone-ink-${tone}`}><Icon size={15} /></span> {long}</td>
                <td className="r num">{r.count}</td>
                <td className="r num muted">{pct(r.count / total)}</td>
                <td className="r num">{money(r.value)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="muted small">
        {stats.auto_approved} approved with no human touch · {stats.human_resolved} resolved by a reviewer
      </p>
    </div>
  )
}

function ReasonTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return (
    <div className="chart-tip">
      <div className="small">{p.reason}</div>
      <strong>{p.count} invoice{p.count === 1 ? '' : 's'}</strong>
    </div>
  )
}

function Reasons({ data }) {
  if (!data.length) return <Empty title="No exceptions yet">Every processed invoice passed all checks.</Empty>
  return (
    <ResponsiveContainer width="100%" height={Math.max(150, data.length * 38 + 30)}>
      <BarChart data={data} layout="vertical" margin={{ left: 4, right: 36, top: 4, bottom: 4 }}>
        <CartesianGrid horizontal={false} stroke="#e7e7e7" />
        <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12, fill: '#666' }} axisLine={{ stroke: '#c2c2c2' }} tickLine={false} />
        <YAxis type="category" dataKey="reason" width={230} tick={{ fontSize: 12, fill: '#344054' }} axisLine={false} tickLine={false} />
        <Tooltip cursor={{ fill: 'rgba(37,125,224,0.07)' }} content={<ReasonTooltip />} />
        <Bar dataKey="count" fill={SERIES_1} radius={[0, 4, 4, 0]} barSize={14} isAnimationActive={false}>
          <LabelList dataKey="count" position="right" fill="#191919" fontSize={12} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

export default function Dashboard() {
  const [stats, setStats] = useState(null)
  const [runs, setRuns] = useState([])
  const [filter, setFilter] = useState('ALL')
  const [q, setQ] = useState('')
  const navigate = useNavigate()

  useEffect(() => {
    let alive = true
    const load = () => Promise.all([api.stats(), api.runs()]).then(([s, r]) => {
      if (alive) { setStats(s); setRuns(r) }
    }).catch(() => {})
    load()
    const t = setInterval(load, 4000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  const shown = useMemo(() => runs.filter((r) => {
    if (filter !== 'ALL' && r.final_status !== filter) return false
    if (!q) return true
    const hay = `${r.filename} ${r.vendor_name} ${r.invoice_number} ${r.po_number} ${r.id}`.toLowerCase()
    return hay.includes(q.toLowerCase())
  }), [runs, filter, q])

  if (!stats) return <div className="page"><p className="muted">Loading…</p></div>

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p className="muted">Every invoice the process has handled, with its outcome and why.</p>
        </div>
      </header>

      <div className="kpis">
        <Kpi label="Invoices processed" value={stats.total} sub={`${stats.human_resolved} resolved by a reviewer`} />
        <Kpi label="Straight-through rate" value={pct(stats.stp_rate)} sub="auto-approved, no human touch" />
        <Kpi label="Waiting for review" value={stats.needs_review} sub={`${money(stats.value_held)} on hold`} />
        <Kpi label="Payments blocked" value={stats.rejected} sub={`${money(stats.value_blocked)} not paid out`} />
        <Kpi label="Value approved" value={compactMoney(stats.value_approved)} sub="scheduled for payment" />
        <Kpi label="Avg processing time" value={duration(stats.avg_duration_ms)} sub="machine time per invoice, PDF to decision" />
      </div>

      <div className="dash-grid">
        <Card title="Outcomes" subtitle="Share of invoices by final decision">
          {stats.total ? <OutcomeMix stats={stats} /> : <Empty icon={Inbox} title="No runs yet" />}
        </Card>
        <Card title="Why invoices were held or rejected" subtitle="Issues raised across all runs (an invoice can raise several)">
          <Reasons data={stats.top_reasons} />
        </Card>
      </div>

      <Card
        title="Run history"
        pad={false}
        actions={
          <div className="table-tools">
            <div className="chips">
              {['ALL', ...STATUS_ORDER].map((s) => (
                <button key={s} className={`chip ${filter === s ? 'active' : ''}`} onClick={() => setFilter(s)}>
                  {s === 'ALL' ? 'All' : DECISION[s].label}
                  <span className="chip-count">{s === 'ALL' ? runs.length : runs.filter((r) => r.final_status === s).length}</span>
                </button>
              ))}
            </div>
            <label className="search">
              <Search size={14} />
              <input placeholder="Search vendor, invoice #, PO…" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
          </div>
        }
      >
        {shown.length === 0 ? (
          <Empty icon={Inbox} title="No matching runs" />
        ) : (
          <div className="table-wrap">
            <table className="table history">
              <thead>
                <tr>
                  <th>Received</th><th>Vendor / file</th><th>Invoice #</th><th>PO</th>
                  <th className="r">Amount</th><th>Read via</th><th>Decision</th><th>Reason</th><th className="r">Time</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.id} onClick={() => navigate(`/runs/${r.id}`)} className="clickable">
                    <td className="nowrap muted small num">{dateTime(r.created_at)}</td>
                    <td>
                      <div className="cell-title">{r.vendor_name || '—'}</div>
                      <div className="muted small truncate">{r.filename}</div>
                    </td>
                    <td className="nowrap">{r.invoice_number || <span className="missing">missing</span>}</td>
                    <td className="nowrap">{r.po_number || '—'}</td>
                    <td className="r num nowrap">{money(r.total, r.currency)}</td>
                    <td><PathBadge path={r.path} /></td>
                    <td><DecisionPill status={r.final_status} running={r.status === 'running' || r.status === 'queued'} small reviewed={!!r.review} /></td>
                    <td className="reason-cell small text-2">{r.headline}</td>
                    <td className="r num muted small nowrap">{duration(r.duration_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
