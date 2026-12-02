import {
  AlertTriangle, CheckCircle2, Circle, Info, Loader2, MinusCircle, OctagonAlert, XCircle,
} from 'lucide-react'

export const DECISION = {
  APPROVED: { label: 'Approved', long: 'Approved for payment', tone: 'good', Icon: CheckCircle2 },
  NEEDS_REVIEW: { label: 'Needs review', long: 'Held for AP review', tone: 'warn', Icon: AlertTriangle },
  REJECTED: { label: 'Rejected', long: 'Rejected', tone: 'bad', Icon: XCircle },
}

export function DecisionPill({ status, running, small, reviewed }) {
  if (running) {
    return (
      <span className={`pill pill-info ${small ? 'pill-sm' : ''}`}>
        <Loader2 size={small ? 12 : 14} className="spin" /> Running
      </span>
    )
  }
  const d = DECISION[status]
  if (!d) return <span className="pill pill-muted">—</span>
  const { Icon } = d
  return (
    <span className={`pill pill-${d.tone} ${small ? 'pill-sm' : ''}`}>
      <Icon size={small ? 12 : 14} /> {d.label}
      {reviewed && <span className="pill-suffix">· human</span>}
    </span>
  )
}

const STAGE_ICON = {
  pending: { Icon: Circle, cls: 'st-pending' },
  running: { Icon: Loader2, cls: 'st-running spin' },
  passed: { Icon: CheckCircle2, cls: 'st-passed' },
  warning: { Icon: AlertTriangle, cls: 'st-warning' },
  failed: { Icon: XCircle, cls: 'st-failed' },
  skipped: { Icon: MinusCircle, cls: 'st-skipped' },
  error: { Icon: OctagonAlert, cls: 'st-failed' },
}

export function StageIcon({ status, size = 18 }) {
  const { Icon, cls } = STAGE_ICON[status] || STAGE_ICON.pending
  return <Icon size={size} className={`stage-icon ${cls}`} aria-label={status} />
}

const RESULT = {
  pass: { Icon: CheckCircle2, cls: 'st-passed', label: 'Pass' },
  info: { Icon: Info, cls: 'st-info', label: 'Info' },
  warn: { Icon: AlertTriangle, cls: 'st-warning', label: 'Warning' },
  fail: { Icon: XCircle, cls: 'st-failed', label: 'Fail' },
}

export function ResultIcon({ result, size = 16 }) {
  const { Icon, cls, label } = RESULT[result] || RESULT.info
  return <Icon size={size} className={`stage-icon ${cls}`} aria-label={label} />
}

export function SeverityTag({ check }) {
  if (check.result === 'pass') return null
  if (check.severity === 'block') return <span className="tag tag-bad">Blocks payment</span>
  if (check.severity === 'review') return <span className="tag tag-warn">Needs human</span>
  return <span className="tag tag-muted">Noted</span>
}

export function Card({ title, subtitle, actions, children, className = '', pad = true }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          <div>
            {title && <h3>{title}</h3>}
            {subtitle && <p className="muted small">{subtitle}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={pad ? 'card-body' : ''}>{children}</div>
    </section>
  )
}

export function Empty({ icon: Icon, title, children }) {
  return (
    <div className="empty">
      {Icon && <Icon size={28} />}
      <strong>{title}</strong>
      {children && <p className="muted">{children}</p>}
    </div>
  )
}

export function PathBadge({ path }) {
  if (!path) return <span className="tag tag-muted">—</span>
  const label = { 'text-layer': 'Text PDF', ocr: 'OCR scan', hybrid: 'Hybrid' }[path] || path
  return <span className={`tag ${path === 'text-layer' ? 'tag-muted' : 'tag-info'}`}>{label}</span>
}
