import { useState, type FormEvent } from 'react'
import { mains } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const NAMES: Record<string, string> = { raw_main: 'Raw water main', gravity_main: 'Gravity main', rising_main: 'Rising main', distribution: 'Distribution', jjm: 'JJM', legacy: 'Legacy' }
const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm'
const two = (v: number) => Number(v.toFixed(2))
const empty = { name: '', main_type: 'raw_main', category: '', length_km: '', overlap_km: '', verified: false, difficulty: 'normal', rate_staff: '', rate_km: '', rate_reason: '', shared_with: '' }

export function MainCorridors() {
  const manage = useAuth().can('hr.manage')
  const [version, setVersion] = useState(0)
  const { data, error } = useLoad(() => mains.estimate(), version)
  const [f, setF] = useState(empty)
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
  const num = (v: string) => (v === '' ? null : Number(v))
  const save = (e: FormEvent) => {
    e.preventDefault()
    run(async () => {
      await mains.add({ ...f, category: f.category || null, length_km: Number(f.length_km), overlap_km: Number(f.overlap_km || 0),
        rate_staff: num(f.rate_staff), rate_km: num(f.rate_km), rate_reason: f.rate_reason || null, shared_with: f.shared_with || null })
      setF(empty)
    })
  }
  const field = (key: 'name' | 'length_km' | 'overlap_km' | 'rate_staff' | 'rate_km' | 'rate_reason' | 'shared_with', label: string, number = false) => (
    <input className={input} placeholder={label} aria-label={label} type={number ? 'number' : 'text'} min={number ? 0 : undefined} step={number ? 'any' : undefined}
      required={key === 'name' || key === 'length_km'} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} />
  )
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <h3 className="font-semibold text-navy">Main and distribution staff</h3>
      {manage && (
        <form onSubmit={save} className="grid gap-2 md:grid-cols-4">
          {field('name', 'Corridor name')}
          <select className={input} value={f.main_type} onChange={(e) => setF({ ...f, main_type: e.target.value })}><option value="raw_main">Raw water main</option><option value="gravity_main">Gravity main</option><option value="rising_main">Rising main</option><option value="distribution">Distribution</option></select>
          <select className={input} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}><option value="">JJM or legacy: not known</option><option value="jjm">JJM</option><option value="legacy">Legacy</option></select>
          <select className={input} value={f.difficulty} onChange={(e) => setF({ ...f, difficulty: e.target.value })}><option value="normal">Normal terrain</option><option value="difficult">Difficult terrain</option></select>
          {field('length_km', 'Length in km', true)}
          {field('overlap_km', 'Km already counted elsewhere', true)}
          {field('shared_with', 'Shared with scheme')}
          <label className="flex items-center gap-2"><input type="checkbox" checked={f.verified} onChange={(e) => setF({ ...f, verified: e.target.checked })} /> Length verified</label>
          {field('rate_staff', 'Special rate: staff', true)}
          {field('rate_km', 'Special rate: per km', true)}
          {field('rate_reason', 'Reason for special rate')}
          <button className="rounded-lg bg-water-600 px-3 py-2 text-sm font-semibold text-white hover:bg-navy">Add corridor</button>
        </form>
      )}
      {(err || error) && <p className="text-xs text-red-700">{err || String(error)}</p>}
      {data?.items.map((i) => (
        <p key={i.id}>
          {i.name} ({NAMES[i.main_type]}, {NAMES[i.category ?? ''] ?? 'JJM or legacy not known'}): {two(i.length_km)} km, overlap {two(i.overlap_km)} km, {i.verified ? 'verified' : 'not verified'}
          {i.rate_staff !== null ? `, special rate ${i.rate_staff} per ${i.rate_km} km` : ''}{i.shared_with ? `, shared with ${i.shared_with}` : ''}
          {manage && <button onClick={() => run(() => mains.remove(i.id))} className="ml-2 text-xs text-red-600 hover:underline">Remove</button>}
        </p>
      ))}
      {data?.rows.map((r) => (
        <p key={r.main_type + r.category} className="font-semibold">
          {NAMES[r.main_type]} {NAMES[r.category]}: {two(r.km)} unique km = {two(r.raw)} FTE, after rounding {two(r.fte)}
          {r.norm ? ` (${r.norm.jurisdiction}, ${r.norm.approved ? 'approved' : 'not approved'})` : ''}
          {r.missing > 0 ? `. Not complete: ${r.missing} corridor(s) have no norm` : ''}
        </p>
      ))}
      {data && data.unverified > 0 && <p className="text-amber-700">{data.unverified} not counted: length not verified</p>}
      {data && data.unknown > 0 && <p className="text-amber-700">{data.unknown} not counted: JJM or legacy not known</p>}
      <p className="text-xs text-amber-700">Sign-off needed: H7 adapted rate for raw and gravity mains ranges from 1 per 8 km to 3 per 10 km. Rising main 1 per 8 km is an illustration. Distribution is 1 per 10 to 15 km; use a special rate with a reason for remote areas.</p>
    </div>
  )
}
