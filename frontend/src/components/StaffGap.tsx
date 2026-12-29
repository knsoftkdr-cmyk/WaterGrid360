import { useState, type FormEvent } from 'react'
import { staffGap } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'

const input = 'rounded-lg border border-slate-200 px-2 py-1 text-xs'
const empty = { division: '', required: '', available: '', source: '' }

export function StaffGap() {
  const manage = useAuth().can('hr.manage')
  const [version, setVersion] = useState(0)
  const { data, error } = useLoad(() => staffGap.get(), version)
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
    run(() => staffGap.save({ division: f.division, required: Number(f.required), available: Number(f.available), source: f.source }))
  }
  const field = (key: keyof typeof empty, text: string, number = false) => (
    <input required className={input} placeholder={text} aria-label={text} type={number ? 'number' : 'text'} min={number ? '0' : undefined}
      step={number ? 'any' : undefined} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} />
  )
  const t = data?.totals
  return (
    <div className="space-y-2 border-t border-slate-100 p-4 text-sm">
      <h3 className="font-semibold text-navy">Staffing gap by division</h3>
      <button type="button" className="text-xs underline" onClick={() => setVersion((v) => v + 1)}>Refresh gap</button>
      {t && <p className="font-semibold">Required {t.required} | Available {t.available} | Gross deficit {t.deficit} | Gross surplus {t.surplus} | Net {t.net > 0 ? `shortage ${t.net}` : t.net < 0 ? `surplus ${-t.net}` : '0'}</p>}
      {(err || error) && <p className="text-xs text-red-700">{err || String(error)}</p>}
      {data?.rows.map((r) => (
        <p key={r.id} className="text-xs">{r.division}: required {r.required}, available {r.available}, deficit {r.deficit}, surplus {r.surplus} ({r.source}){' '}
          {manage && <button className="text-red-600 hover:underline" onClick={() => run(() => staffGap.remove(r.id))}>Remove</button>}</p>
      ))}
      {manage && (
        <form onSubmit={save} className="flex flex-wrap items-center gap-2">
          {field('division', 'Division')}
          {field('required', 'Required FTE', true)}
          {field('available', 'Available FTE', true)}
          {field('source', 'Source')}
          <button className="rounded-lg bg-water-600 px-3 py-1 text-xs font-semibold text-white">Save division</button>
        </form>
      )}
      {data && <p className="text-xs text-slate-500">For reference, not in the totals: this system calculates {data.live.required} FTE required and {data.live.available} FTE deployed. Headworks and scheme sharing are not included, and norms may be drafts.</p>}
    </div>
  )
}
