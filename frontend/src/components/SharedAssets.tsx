import { useState, type FormEvent } from 'react'
import { shares } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm'
const two = (v: number) => Number(v.toFixed(2))
const empty = { asset_id: '', scheme: '', share_pct: '', is_host: false, rationale: '', duties: '' }

export function SharedAssets() {
  const manage = useAuth().can('hr.manage')
  const [version, setVersion] = useState(0)
  const { data, error } = useLoad(() => shares.list(), version)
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
  const save = (e: FormEvent) => {
    e.preventDefault()
    const asset = data?.assets.find((a) => a.id === f.asset_id)
    if (!asset) return
    run(async () => {
      await shares.add({ ...f, kind: asset.kind, share_pct: Number(f.share_pct) })
      setF({ ...empty, asset_id: f.asset_id })
    })
  }
  const field = (key: 'scheme' | 'share_pct' | 'rationale' | 'duties', label: string) => (
    <input className={input} placeholder={label} aria-label={label} required type={key === 'share_pct' ? 'number' : 'text'}
      step={key === 'share_pct' ? 'any' : undefined} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} />
  )
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <h3 className="font-semibold text-navy">Shared assets between schemes</h3>
      <button type="button" className="text-xs underline" onClick={() => setVersion((v) => v + 1)}>Refresh list</button>
      {manage && (
        <form onSubmit={save} className="grid gap-2 md:grid-cols-3">
          <select className={input} required value={f.asset_id} onChange={(e) => setF({ ...f, asset_id: e.target.value })}>
            <option value="">Choose asset or corridor</option>
            {data?.assets.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.type.replace('_', ' ')})</option>)}
          </select>
          {field('scheme', 'Scheme name')}
          {field('share_pct', 'Share %')}
          {field('rationale', 'Reason for this share')}
          {field('duties', 'On-site duties')}
          <label className="flex items-center gap-2"><input type="checkbox" checked={f.is_host} onChange={(e) => setF({ ...f, is_host: e.target.checked })} /> Host scheme</label>
          <button className="rounded-lg bg-water-600 px-3 py-2 text-sm font-semibold text-white hover:bg-navy">Add share</button>
        </form>
      )}
      {(err || error) && <p className="text-xs text-red-700">{err || String(error)}</p>}
      {data?.assets.map((a) => {
        const mine = data.shares.filter((s) => s.asset_id === a.id)
        if (mine.length === 0) return null
        const total = mine.reduce((sum, s) => sum + s.share_pct, 0)
        return (
          <div key={a.id}>
            <p className="font-semibold">{a.name}: {a.fte === null ? 'no norm' : `${two(a.fte)} FTE`}, allocated {two(total)}%</p>
            {mine.map((s) => (
              <p key={s.id}>
                {s.scheme}{s.is_host ? ' (host)' : ''}: {two(s.share_pct)}%{a.fte === null ? '' : ` = ${two((a.fte * s.share_pct) / 100)} FTE`}. {s.duties}
                {manage && <button onClick={() => run(() => shares.remove(s.id))} className="ml-2 text-xs text-red-600 hover:underline">Remove</button>}
              </p>
            ))}
            {total < 99.999 && <p className="text-amber-700">{two(100 - total)}% not allocated</p>}
            {!mine.some((s) => s.is_host) && <p className="text-amber-700">No host scheme chosen</p>}
          </div>
        )
      })}
    </div>
  )
}
