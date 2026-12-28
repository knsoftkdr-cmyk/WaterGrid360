import { useState, type FormEvent } from 'react'
import { norms, type StaffNorm } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const TYPES: Record<string, string> = { intake: 'Intake', headworks: 'Headworks', pump_station: 'Pump station', rsfp: 'RSFP', ssfp: 'SSFP', oht: 'OHT', gsr: 'GSR', raw_main: 'Raw water main', gravity_main: 'Gravity main', rising_main: 'Rising main', distribution: 'Distribution' }
const CATS: Record<string, string> = { jjm: 'JJM', legacy: 'Legacy', all: 'No split (headworks)' }
const UNITS: Record<string, string> = { asset: 'asset(s)', km: 'km' }
const ROUND: Record<string, string> = { none: 'No rounding', nearest: 'Round to nearest', up: 'Round up' }
const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm'
const empty = { component_type: '', category: '', jurisdiction: '', unit: 'asset', per_qty: '1', staff: '', benchmark_staff: '', min_mld: '', max_mld: '', rounding: 'none', source: '', note: '', effective_from: '' }
const num = (v: string) => (v === '' ? null : Number(v))

function Options({ items, blank }: { items: Record<string, string>; blank?: string }) {
  return <>{blank && <option value="">{blank}</option>}{Object.entries(items).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</>
}

export function Norms() {
  const { can } = useAuth()
  const manage = can('hr.manage')
  const [version, setVersion] = useState(0)
  const list = useLoad(() => norms.list(), version)
  const [f, setF] = useState(empty)
  const [refs, setRefs] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const run = async (action: () => Promise<unknown>) => {
    setErr('')
    try {
      await action()
      setVersion((v) => v + 1)
    } catch (x) {
      setErr((x as Error).message)
    }
  }
  const field = (k: keyof typeof empty, label: string, type = 'text', required = false) => (
    <label className="text-xs text-slate-500">{label}
      <input className={input} type={type} step={type === 'number' ? 'any' : undefined} min={type === 'number' ? 0 : undefined} required={required} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
    </label>
  )
  const pick = (k: keyof typeof empty, label: string, items: Record<string, string>, blank?: string) => (
    <label className="text-xs text-slate-500">{label}
      <select className={input} required value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })}><Options items={items} blank={blank} /></select>
    </label>
  )
  const save = (e: FormEvent) => {
    e.preventDefault()
    run(() => norms.add({ ...f, per_qty: Number(f.per_qty), staff: Number(f.staff), benchmark_staff: num(f.benchmark_staff), min_mld: num(f.min_mld), max_mld: num(f.max_mld) }))
  }
  const rows: StaffNorm[] = list.data ?? []
  return (
    <div className="space-y-4 rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200/70">
      <h2 className="font-semibold text-navy">Staffing norms</h2>
      {manage && (
        <form onSubmit={save} className="grid items-end gap-2 md:grid-cols-4">
          {pick('component_type', 'Component', TYPES, 'Select')}
          {pick('category', 'JJM or legacy', CATS, 'Select')}
          {field('jurisdiction', 'Jurisdiction', 'text', true)}
          {field('effective_from', 'Effective from', 'date', true)}
          {field('staff', 'Staff (FTE)', 'number', true)}
          {field('per_qty', 'For how many', 'number', true)}
          {pick('unit', 'Unit', UNITS)}
          {pick('rounding', 'Rounding', ROUND)}
          {field('benchmark_staff', 'CPHEEO benchmark staff', 'number')}
          {field('min_mld', 'Minimum MLD', 'number')}
          {field('max_mld', 'Maximum MLD', 'number')}
          {field('source', 'Source', 'text', true)}
          {field('note', 'Applicability or exception reason')}
          <button className="rounded-lg bg-water-600 px-3 py-2 text-sm font-semibold text-white hover:bg-navy">Save draft</button>
        </form>
      )}
      {(err || list.error) && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err || String(list.error)}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-[11px] uppercase text-slate-500">
            <tr>{['Component', 'Category', 'Norm', 'Benchmark', 'MLD', 'From', 'Source', 'Approval'].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((n) => (
              <tr key={n.id}>
                <td className="px-3 py-2">{TYPES[n.component_type]}</td>
                <td className="px-3 py-2">{CATS[n.category]}</td>
                <td className="px-3 py-2">{n.staff} per {n.per_qty} {UNITS[n.unit]}, {ROUND[n.rounding]}</td>
                <td className="px-3 py-2">{n.benchmark_staff ?? '-'}</td>
                <td className="px-3 py-2">{n.min_mld ?? '-'} to {n.max_mld ?? '-'}</td>
                <td className="px-3 py-2">{n.effective_from}</td>
                <td className="px-3 py-2">{n.jurisdiction}: {n.source}{n.note ? ` (${n.note})` : ''}</td>
                <td className="px-3 py-2">
                  {n.approved_by ? <span className="text-green-700">Approved: {n.approval_ref}</span> : manage ? (
                    <span className="flex items-center gap-2">
                      <input className={input} placeholder="Order number" value={refs[n.id] ?? ''} onChange={(e) => setRefs({ ...refs, [n.id]: e.target.value })} />
                      <button onClick={() => run(() => norms.approve(n.id, refs[n.id] ?? ''))} className="text-xs text-water-600 hover:underline">Approve</button>
                      <button onClick={() => run(() => norms.remove(n.id))} className="text-xs text-red-600 hover:underline">Remove</button>
                    </span>
                  ) : <span className="text-amber-700">Not approved</span>}
                  {!n.approved_by && manage && <span className="text-xs text-amber-700">Not approved</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {list.data?.length === 0 && <p className="text-sm text-slate-500">No norms yet.</p>}
    </div>
  )
}
