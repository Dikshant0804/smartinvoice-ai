import { useEffect, useState } from 'react'
import { NavLink, Route, Routes, useNavigate } from 'react-router-dom'
import { ClipboardList, Database, FileStack, LayoutDashboard, RotateCcw, ScanText, Sparkles, UploadCloud } from 'lucide-react'
import { api } from './api'
import ProcessPage from './pages/ProcessPage.jsx'
import RunPage from './pages/RunPage.jsx'
import Dashboard from './pages/Dashboard.jsx'
import PurchaseOrders from './pages/PurchaseOrders.jsx'

function StatusRow({ icon: Icon, label, value, ok }) {
  return (
    <div className="sys-row">
      <Icon size={14} />
      <span className="sys-label">{label}</span>
      <span className={`sys-value ${ok ? 'ok' : 'fallback'}`}>
        <i className="dot" /> {value}
      </span>
    </div>
  )
}

export default function App() {
  const [health, setHealth] = useState(null)
  const navigate = useNavigate()

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ ok: false }))
  }, [])

  async function reset() {
    if (!confirm('Clear all run history and restore every PO balance? (Use this before a demo.)')) return
    await api.reset()
    navigate('/')
    window.location.reload()
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><FileStack size={18} /></div>
          <div>
            <div className="brand-name">SmartInvoice AI</div>
            <div className="brand-sub">Accounts payable automation</div>
          </div>
        </div>

        <nav className="nav">
          <NavLink to="/" end><UploadCloud size={17} /> Process invoice</NavLink>
          <NavLink to="/dashboard"><LayoutDashboard size={17} /> Dashboard</NavLink>
          <NavLink to="/purchase-orders"><ClipboardList size={17} /> Purchase orders</NavLink>
        </nav>

        <div className="sys">
          <div className="sys-title">System</div>
          {!health && <div className="muted small">Connecting…</div>}
          {health && health.ok === false && <div className="sys-down">API not reachable</div>}
          {health?.ok && (
            <>
              <StatusRow icon={Sparkles} label="AI extraction"
                value={health.gemini ? 'Gemini' : 'Rule-based'} ok={health.gemini} />
              <StatusRow icon={ScanText} label="OCR" value={health.ocr ? 'Ready' : 'Off'} ok={health.ocr} />
              <StatusRow icon={Database} label="Database"
                value={health.store === 'mongodb' ? 'MongoDB' : 'Local file'} ok={health.store === 'mongodb'} />
              <div className="sys-policy">
                PO tolerance: {health.tolerance.pct}% / ${health.tolerance.abs}
              </div>
            </>
          )}
          <button className="btn btn-ghost btn-sm reset" onClick={reset}>
            <RotateCcw size={14} /> Reset demo data
          </button>
        </div>
      </aside>

      <main className="main">
        <Routes>
          <Route path="/" element={<ProcessPage />} />
          <Route path="/runs/:id" element={<RunPage />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/purchase-orders" element={<PurchaseOrders />} />
          <Route path="*" element={<ProcessPage />} />
        </Routes>
      </main>
    </div>
  )
}
