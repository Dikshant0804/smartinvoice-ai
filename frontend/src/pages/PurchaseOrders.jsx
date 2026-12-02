import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { Card } from '../components/ui.jsx'
import { day, money } from '../format'

export default function PurchaseOrders() {
  const [pos, setPos] = useState([])
  useEffect(() => {
    api.purchaseOrders().then(setPos).catch(() => {})
  }, [])

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Purchase orders</h1>
          <p className="muted">
            The procurement side of the match. Approved invoices draw down each PO's balance, which is how the process
            catches split invoices that together exceed the PO.
          </p>
        </div>
      </header>
      <Card pad={false}>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>PO</th><th>Vendor</th><th>Description</th><th>Buyer</th><th>Status</th>
                <th className="r">PO amount</th><th className="r">Billed</th><th className="r">Remaining</th><th style={{ width: 170 }}>Consumed</th><th>Invoices</th>
              </tr>
            </thead>
            <tbody>
              {pos.map((p) => {
                const used = p.po_amount ? p.billed_amount / p.po_amount : 0
                return (
                  <tr key={p.po_number}>
                    <td className="nowrap"><strong>{p.po_number}</strong><div className="muted small">{day(p.issued_date)}</div></td>
                    <td>{p.vendor_name}<div className="muted small">{p.vendor_id}</div></td>
                    <td className="small">{p.description}</td>
                    <td className="nowrap small">{p.buyer}</td>
                    <td><span className={`tag ${p.status === 'open' ? 'tag-good' : 'tag-muted'}`}>{p.status}</span></td>
                    <td className="r num">{money(p.po_amount, p.currency)}</td>
                    <td className="r num">{money(p.billed_amount, p.currency)}</td>
                    <td className="r num">{money(p.remaining, p.currency)}</td>
                    <td>
                      <div className="meter"><div className={used > 1.0001 ? 'over' : ''} style={{ width: `${Math.min(used, 1) * 100}%` }} /></div>
                      <div className="muted small num">{(used * 100).toFixed(0)}%</div>
                    </td>
                    <td className="small">
                      {p.invoices.length === 0 && <span className="muted">—</span>}
                      {p.invoices.map((i) => (
                        <Link key={i.run_id} className="inv-chip" to={`/runs/${i.run_id}`}>{i.invoice_number || i.run_id}</Link>
                      ))}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
