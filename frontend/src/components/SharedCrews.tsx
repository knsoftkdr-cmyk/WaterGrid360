import { useState } from 'react'
import { sharedCrews, type SharedItem } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const NAMES: Record<string, string> = { oht: 'OHT', gsr: 'GSR', pump_station: 'Pump station', rsfp: 'RSFP', ssfp: 'SSFP', intake: 'Intake', headworks: 'Headworks' }
const input = 'rounded-lg border border-slate-200 px-3 py-2 text-sm'

type Host = { id: string; site_name: string; component_type: string }

function Row({ item, hosts, onSaved }: { item: SharedItem; hosts: Host[]; onSaved: () => void }) {
  const manage = useAuth().can('hr.manage')
  const [host, setHost] = useState(item.host_id ?? '')
  const [ref, setRef] = useState(item.sharing_ref ?? '')
  const [safety, setSafety] = useState(item.safety_ok)
  const [err, setErr] = useState('')
  const approved = item.safety_ok && !!item.sharing_ref && hosts.some((h) => h.id === item.host_id)
  const save = async () => {
    setErr('')
    try {
      await sharedCrews.save(item.id, { host_id: host || null, sharing_ref: ref.trim() || null, safety_ok: safety })
      onSaved()
    } catch (x) {
      setErr((x as Error).message)
    }
  }
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <span className="w-48">{item.site_name} ({NAMES[item.component_type]})</span>
        <select className={input} disabled={!manage} value={host} onChange={(e) => setHost(e.target.value)}>
          <option value="">Host crew: not set</option>
          {hosts.map((h) => <option key={h.id} value={h.id}>{h.site_name} ({NAMES[h.component_type]})</option>)}
        </select>
        <input className={input} disabled={!manage} placeholder="Sharing order number" maxLength={100} value={ref} onChange={(e) => setRef(e.target.value)} />
        <label className="flex items-center gap-2"><input type="checkbox" disabled={!manage} checked={safety} onChange={(e) => setSafety(e.target.checked)} /> Safety cover confirmed</label>
        {manage && <button onClick={save} className="text-xs font-semibold text-water-600 hover:underline">Save</button>}
      </div>
      <p className={approved ? 'text-xs text-slate-500' : 'text-xs text-amber-700'}>{approved ? 'Shared crew approved: no extra staff' : 'Sharing not approved: still counted'}</p>
      {err && <p className="text-xs text-red-700">{err}</p>}
    </div>
  )
}

export function SharedCrews({ onSaved }: { onSaved: () => void }) {
  const { data, error } = useLoad(() => sharedCrews.list())
  if (error) return <p className="text-xs text-red-700">{String(error)}</p>
  if (!data) return null
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <h3 className="font-semibold text-navy">Co-located storage, intakes and shared crews</h3>
      {data.items.length === 0 && <p className="text-slate-500">No co-located storage or intake.</p>}
      {data.items.map((i) => <Row key={i.id} item={i} hosts={data.hosts} onSaved={onSaved} />)}
    </div>
  )
}
