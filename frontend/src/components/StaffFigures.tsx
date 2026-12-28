import { useState, type FormEvent } from 'react'
import { figures, type FigureRow } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm'
const two = (v: number | null | undefined) => (v === null || v === undefined ? '-' : String(Number(v.toFixed(2))))
const differs = (a: number | null | undefined, b: number | null | undefined) =>
  a !== null && a !== undefined && b !== null && b !== undefined && Math.abs(a - b) > 0.01
const label = (r: FigureRow) => `${r.component_type.replace('_', ' ')} (${r.category})`
const NOTES: Record<string, string> = {
  pump_station: 'H10 wording appears reversed.',
  rsfp: 'H7 text and H14 header differ.',
  ssfp: 'H16 rates differ from H7.',
  gsr: 'H24-26 and H7 differ for legacy storage.',
}
const empty = { key: '', annex: '', actual: '', source: '', selected: '', justification: '' }

export function StaffFigures() {
  const manage = useAuth().can('hr.manage')
  const [version, setVersion] = useState(0)
  const { data, error } = useLoad(() => figures.list(), version)
  const [f, setF] = useState(empty)
  const [err, setErr] = useState('')
  const rowOf = (key: string) => data?.find((r) => `${r.component_type}:${r.category}` === key)
  const num = (v: string) => (v === '' ? null : Number(v))
  const choose = (key: string) => {
    const s = rowOf(key)?.saved
    setF({ key, annex: String(s?.annex_total ?? ''), actual: String(s?.approved_actual ?? ''), source: s?.source ?? '',
      selected: s?.selected ?? '', justification: s?.justification ?? '' })
  }
  const save = async (e: FormEvent) => {
    e.preventDefault()
    const row = rowOf(f.key)
    if (!row) return
    setErr('')
    try {
      await figures.save({ component_type: row.component_type, category: row.category, annex_total: num(f.annex),
        approved_actual: num(f.actual), source: f.source, selected: f.selected || null, justification: f.justification || null })
      setVersion((v) => v + 1)
    } catch (x) {
      setErr((x as Error).message)
    }
  }
  const field = (key: 'annex' | 'actual' | 'source' | 'justification', text: string, number = false) => (
    <input className={input} placeholder={text} aria-label={text} type={number ? 'number' : 'text'} step={number ? 'any' : undefined}
      required={key === 'source'} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} />
  )
  const shown = data?.filter((r) => r.saved || (r.calculated ?? 0) > 0) ?? []
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <h3 className="font-semibold text-navy">Staffing figures and discrepancies</h3>
      <button type="button" className="text-xs underline" onClick={() => setVersion((v) => v + 1)}>Refresh figures</button>
      {manage && (
        <form onSubmit={save} className="grid gap-2 md:grid-cols-3">
          <select className={input} required value={f.key} onChange={(e) => choose(e.target.value)}>
            <option value="">Choose component</option>
            {data?.map((r) => <option key={label(r)} value={`${r.component_type}:${r.category}`}>{label(r)}</option>)}
          </select>
          {field('annex', 'Annex total (FTE)', true)}
          {field('actual', 'Approved actual (FTE)', true)}
          {field('source', 'Source or annex page')}
          <select className={input} value={f.selected} onChange={(e) => setF({ ...f, selected: e.target.value })}>
            <option value="">Sanctioned figure: not chosen</option>
            <option value="calculated">Use calculated</option>
            <option value="annex">Use annex total</option>
            <option value="actual">Use approved actual</option>
          </select>
          {field('justification', 'Engineer justification')}
          <button className="rounded-lg bg-water-600 px-3 py-2 text-sm font-semibold text-white hover:bg-navy">Save figures</button>
        </form>
      )}
      {(err || error) && <p className="text-xs text-red-700">{err || String(error)}</p>}
      {shown.map((r) => {
        const s = r.saved
        const flags = [
          differs(s?.annex_total, r.calculated) && 'annex differs from calculated',
          differs(s?.approved_actual, r.calculated) && 'actual differs from calculated',
          differs(s?.annex_total, s?.approved_actual) && 'annex differs from actual',
          s && r.calculated === null && 'no calculated figure (norm missing or not calculated here)',
          s?.selected === 'calculated' && differs(s.selected_value, r.calculated) && 'calculated changed after sign-off',
        ].filter(Boolean)
        return (
          <div key={label(r)}>
            <p className="font-semibold">{label(r)}: calculated {two(r.calculated)}, annex {two(s?.annex_total)}, actual {two(s?.approved_actual)}</p>
            {flags.length > 0 && <p className="text-amber-700">Check: {flags.join('; ')}</p>}
            {s?.selected && <p>Sanctioned: {two(s.selected_value)} FTE ({s.selected}). {s.justification}</p>}
            {NOTES[r.component_type] && <p className="text-xs text-amber-700">{NOTES[r.component_type]}</p>}
          </div>
        )
      })}
    </div>
  )
}
