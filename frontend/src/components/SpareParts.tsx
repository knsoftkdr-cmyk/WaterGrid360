/** What other screens show from the one central inventory. */
import { Package } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useLoad } from '../hooks'
import { spareApi } from '../spareApi'
import { Badge, Card } from './ui'

export const STOCK: Record<string, [string, string]> = { ok: ['In stock', 'ok'], low: ['Low stock', 'due_soon'], out: ['Out of stock', 'breached'] }
export const REQUEST: Record<string, [string, string]> = { pending: ['Pending', 'due_soon'], approved: ['Approved', 'off'], issued: ['Issued', 'ok'], rejected: ['Rejected', 'breached'] }
const link = 'text-[13px] font-medium text-water-700 hover:underline'

export function SpareParts({ query, request, title = 'Spare parts' }: { query: string; request?: string; title?: string }) {
  const { data } = useLoad(() => spareApi.context(query), query)
  if (!data || (!data.parts.length && !data.requests.length && !request)) return null
  return (
    <Card title={title} action={request ? <Link className={link} to={`/spares?tab=requests&${request}`}>Request part</Link> : undefined}>
      <div className="space-y-2 text-[13px]">
        {data.parts.map((p) => <p key={p.id} className="flex flex-wrap items-center gap-2"><Package size={14} className="text-slate-400" />{p.name} <span className="text-slate-500">{p.quantity} {p.unit}</span><Badge status={STOCK[p.stock][1]} label={STOCK[p.stock][0]} /></p>)}
        {data.requests.map((r) => <p key={r.id} className="flex flex-wrap items-center gap-2"><Link className={link} to="/spares?tab=requests">{r.ref}</Link>{r.name} × {r.quantity} {r.unit}{r.returned > 0 && ` (${r.returned} returned)`}<Badge status={REQUEST[r.status][1]} label={REQUEST[r.status][0]} /></p>)}
        {!data.parts.length && !data.requests.length && <p className="text-slate-500">No parts linked or requested yet.</p>}
      </div>
    </Card>
  )
}

export function PlannedSpares() {
  const { data } = useLoad(spareApi.planned)
  if (!data?.length) return null
  return (
    <Card title="Planned spare requirements">
      <p className="mb-2 text-[12px] text-slate-500">Open requests linked to maintenance schedules. Stock is not deducted until issue.</p>
      {data.map((r) => <p key={r.id} className="text-[13px]">{r.reference} · {r.name} × {r.quantity} {r.unit} · in stock {r.in_stock} · {REQUEST[r.status][0]}</p>)}
    </Card>
  )
}

export function SpareReports() {
  return (
    <Card title="Spare parts reports">
      <div className="flex flex-wrap gap-4">
        {[['inventory', 'Inventory'], ['usage', 'Usage'], ['low-stock', 'Low stock']].map(([k, label]) => <button key={k} type="button" className={link} onClick={() => void spareApi.download(`/export/${k}`, `spares-${k}.xlsx`)}>{label} (Excel)</button>)}
      </div>
    </Card>
  )
}
