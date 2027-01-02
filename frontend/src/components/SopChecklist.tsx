/** The approved checklist an operator follows, on a maintenance record or a work order. */
import { useState } from 'react'
import { ShieldAlert } from 'lucide-react'
import { formatIST, useLoad } from '../hooks'
import { sopApi, type Applicable, type Sheet } from '../sopApi'
import { Card, Notice } from './ui'

function Items({ sops, onChange }: { sops: Applicable[]; onChange: (s: Sheet[]) => void }) {
  const [sheets, setSheets] = useState<Record<string, Sheet>>({})
  const set = (id: string, patch: Partial<Sheet>) => {
    const next = { ...sheets, [id]: { sop_id: id, done: [], acknowledged: false, note: null, ...sheets[id], ...patch } }
    setSheets(next)
    onChange(sops.filter((s) => !s.done_by).map((s) => next[s.id] ?? { sop_id: s.id, done: [], acknowledged: false, note: null }))
  }
  return (
    <div className="space-y-3 text-[13px] text-ink">
      {sops.map((s) => (
        <fieldset key={s.id} className="rounded-lg border border-slate-200 bg-white p-3">
          <legend className="px-1 font-semibold">{s.title} · v{s.version}</legend>
          {s.done_by ? <p className="text-slate-500">Completed by {s.done_by.acknowledged_by}, {formatIST(s.done_by.acknowledged_at)}</p> : <>
            {s.tasks.map((t) => (
              <label key={t.id} className="flex items-start gap-2 py-1">
                <input type="checkbox" className="mt-0.5" checked={sheets[s.id]?.done.includes(t.id) ?? false}
                  onChange={(e) => set(s.id, { done: e.target.checked ? [...(sheets[s.id]?.done ?? []), t.id] : (sheets[s.id]?.done ?? []).filter((x) => x !== t.id) })} />
                <span>{t.kind === 'safety' && <ShieldAlert size={14} className="mr-1 inline text-amber-600" />}{t.text}{t.frequency && <span className="text-slate-500"> · {t.frequency}</span>}{t.page && <span className="text-slate-400"> (p. {t.page})</span>}</span>
              </label>
            ))}
            <input className="mt-2 w-full rounded-md border border-slate-200 px-2 py-1" placeholder="Note (needed if any item is not done)" maxLength={1000} onChange={(e) => set(s.id, { note: e.target.value || null })} />
            <label className="mt-2 flex items-center gap-2 font-medium"><input type="checkbox" checked={sheets[s.id]?.acknowledged ?? false} onChange={(e) => set(s.id, { acknowledged: e.target.checked })} />I have read this checklist and recorded what I actually did</label>
          </>}
        </fieldset>
      ))}
    </div>
  )
}

export function SopChecklist({ scheduleId, onChange }: { scheduleId: string; onChange: (s: Sheet[]) => void }) {
  const { data, error } = useLoad(async () => {
    const sops = await sopApi.applicable(`schedule=${scheduleId}`)
    onChange(sops.map((s) => ({ sop_id: s.id, done: [], acknowledged: false, note: null })))
    return sops
  }, scheduleId)
  if (error) return <Notice kind="error">{error}</Notice>
  return data?.length ? <Items sops={data} onChange={onChange} /> : null
}

export function WorkOrderChecklist({ incidentRef }: { incidentRef: string }) {
  const [version, setVersion] = useState(0)
  const [sheets, setSheets] = useState<Sheet[]>([])
  const [error, setError] = useState('')
  const { data } = useLoad(() => sopApi.applicable(`incident=${encodeURIComponent(incidentRef)}`), `${incidentRef}:${version}`)
  if (!data?.length) return null
  const ready = sheets.filter((s) => s.acknowledged)
  const save = () => sopApi.completeOrder(incidentRef, ready).then(() => { setError(''); setSheets([]); setVersion((v) => v + 1) }, (e: Error) => setError(e.message))
  return (
    <Card title="Approved checklist">
      <Items key={version} sops={data} onChange={setSheets} />
      {error && <Notice kind="error">{error}</Notice>}
      {data.some((s) => !s.done_by) && <>
        <p className="mt-2 text-[12px] text-slate-500">Attach photos or documents as evidence on this work order.</p>
        <button type="button" disabled={!ready.length} onClick={save} className="mt-2 rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy disabled:opacity-50">Record checklist</button>
      </>}
    </Card>
  )
}
