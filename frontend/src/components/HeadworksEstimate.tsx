import { useState } from 'react'
import { headworks, type Headworks } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const input = 'rounded-lg border border-slate-200 px-2 py-1 text-sm'
const two = (v: number) => Number(v.toFixed(2))

function Row({ item, manage, onSaved }: { item: Headworks; manage: boolean; onSaved: () => void }) {
  const [gravity, setGravity] = useState(item.gravity === null ? '' : item.gravity ? 'yes' : 'no')
  const [actual, setActual] = useState(item.actual_staff?.toString() ?? '')
  const [reason, setReason] = useState(item.override_reason ?? '')
  const [msg, setMsg] = useState('')
  const save = async () => {
    setMsg('')
    try {
      await headworks.save(item.id, { gravity: gravity === '' ? null : gravity === 'yes', actual_staff: actual === '' ? null : Number(actual), override_reason: reason || null })
      onSaved()
    } catch (x) {
      setMsg((x as Error).message)
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="w-40">{item.site_name}</span>
      <select className={input} disabled={!manage} value={gravity} onChange={(e) => setGravity(e.target.value)}>
        <option value="">Gravity: not known</option><option value="yes">Gravity</option><option value="no">Not gravity</option>
      </select>
      <input className={input} disabled={!manage} type="number" min={0} step="any" placeholder="Actual staff" value={actual} onChange={(e) => setActual(e.target.value)} />
      <input className={input} disabled={!manage} placeholder="Reason for actual" value={reason} onChange={(e) => setReason(e.target.value)} />
      {manage && <button onClick={save} className="text-xs font-semibold text-water-600 hover:underline">Save</button>}
      {msg && <span className="text-xs text-red-700">{msg}</span>}
    </div>
  )
}

export function HeadworksEstimate() {
  const { can } = useAuth()
  const [version, setVersion] = useState(0)
  const { data, error } = useLoad(() => headworks.estimate(), version)
  if (error) return <p className="text-xs text-red-700">{String(error)}</p>
  if (!data) return null
  const { items, norm } = data
  const running = items.filter((i) => i.op_status === 'operational')
  const working = running.filter((i) => !i.approved_share)
  const shared = running.length - working.length
  const unapproved = working.filter((i) => i.co_located).length
  const eligible = working.filter((i) => i.gravity === true)
  const rate = norm ? norm.staff / norm.per_qty : null
  const unknown = working.filter((i) => i.gravity === null).length
  const other = working.filter((i) => i.gravity === false).length
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <h3 className="font-semibold text-navy">Intake / headworks staff {norm && !norm.approved ? '(draft estimate)' : 'estimate'}</h3>
      {items.map((i) => <Row key={i.id} item={i} manage={can('hr.manage')} onSaved={() => setVersion((v) => v + 1)} />)}
      {norm && rate !== null ? (
        <>
          <p>By norm: {eligible.length} eligible gravity headworks x {two(rate)} = {two(eligible.length * rate)} FTE ({norm.jurisdiction}, {norm.approved ? 'approved' : 'not approved'})</p>
          <p className="font-semibold">Total with actual figures: {two(eligible.reduce((sum, i) => sum + (i.actual_staff ?? rate), 0))} FTE</p>
        </>
      ) : <p>No headworks norm saved</p>}
      {shared > 0 && <p className="text-slate-500">{shared} co-located with approved shared crew, no extra staff</p>}
      {unapproved > 0 && <p className="text-amber-700">{unapproved} co-located but sharing not approved, not treated as shared</p>}
      {other > 0 && <p className="text-slate-500">{other} not gravity: this formula does not apply</p>}
      {unknown > 0 && <p className="text-amber-700">{unknown} not counted: gravity or not is not known</p>}
    </div>
  )
}
