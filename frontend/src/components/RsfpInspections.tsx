/** RSFP inspections and defects, inside Filter Operations & Backwash. Physical observations are the only typing. */
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'
import { Loading, Notice } from './ui'

type Colour = 'green' | 'orange' | 'red' | 'grey'
type Option = { id: string; label: string }
type Data = {
  summary: { completed: number; pending: number; open: number; resolved: number }
  items: { id: string; name: string; category: string; asset: string | null; schedule: string; next_due: string; colour: Colour; status: string }[]
  history: { id: string; item: string; operator: string; at: string; record: string; review_status: string; reviewed_by: string | null; review_note: string | null; sop: string; readings: Reading[]; findings: { task: string; result: string; note: string | null; incident: string | null }[] }[]
  defects: { id: string; item: string; task_text: string; severity: string; raised_at: string; incident: string; status: string; assigned_to: string | null; spares: number; evidence: number }[]
  options: { sops: Option[]; devices: Option[]; filters: Option[]; schedules: Option[]; assignees: Option[] }
  can: { setup: boolean; record: boolean; review: boolean }; me: string
}
type Reading = { name: string; unit: string | null; value: number | null; at: string | null; status: string }
type FormData_ = { item: string; asset: string | null; sop: string; sop_id: string; tasks: { id: string; kind: string; text: string; frequency: string | null }[]; readings: Reading[] }
type Answer = { result: string; note: string; severity: string; assignee: string; photo: File | null }

const DOT: Record<Colour, string> = { green: 'bg-emerald-500', orange: 'bg-amber-500', red: 'bg-red-600', grey: 'bg-slate-400' }
const LEGEND: Record<Colour, string> = { green: 'Approved inspection, no open defect', orange: 'Overdue or awaiting review', red: 'Open defect', grey: 'Not inspected or incomplete' }
const CATEGORIES = ['pump', 'motor', 'valve', 'lubrication', 'filter_media', 'under_drain', 'gallery', 'hygiene', 'mechanical', 'electrical']
const RESULT: Record<string, string> = { normal: 'Normal', defect: 'Defect Found', not_inspected: 'Not Inspected', not_applicable: 'Not Applicable' }
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-[13px]'
const primary = 'rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700'

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api/v1/maintenance${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (res.ok) return res.json()
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : (d?.[0]?.msg ?? `Request failed (${res.status})`))
}
async function photo(incident: string, file: File) {
  const q = new URLSearchParams({ filename: file.name, description: 'Photo from RSFP inspection', kind: file.type === 'application/pdf' ? 'document' : 'photo' })
  const res = await fetch(`/api/v1/incidents/${incident}/evidence/file?${q}`, { method: 'POST', body: file, headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': file.type } })
  if (!res.ok) throw new Error(incident)
}

function Readings({ rows }: { rows: Reading[] }) {
  if (!rows.length) return <p className="text-amber-600">No sensors are linked to this equipment. Judge it by what you see.</p>
  return (
    <ul className="grid gap-1 sm:grid-cols-2">{rows.map((r) => <li key={r.name} className={r.status === 'current' ? '' : 'text-amber-600'}>{r.name}: <b>{r.value ?? '—'}</b> {r.unit} · {r.status}{r.at && ` (${formatIST(r.at)})`}</li>)}</ul>
  )
}

function NewInspection({ d, done, close }: { d: Data; done: (message: string) => void; close: () => void }) {
  const [item, setItem] = useState('')
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const form = useLoad(() => (item ? call<FormData_>(`/rsfp/items/${item}/form`) : Promise.resolve(null)), item)
  const f = form.data && item ? form.data : null
  const get = (id: string): Answer => answers[id] ?? { result: '', note: '', severity: 'medium', assignee: '', photo: null }
  const set = (id: string, patch: Partial<Answer>) => setAnswers((a) => ({ ...a, [id]: { ...get(id), ...a[id], ...patch } }))
  const ready = f && f.tasks.every((t) => get(t.id).result && (get(t.id).result !== 'defect' || get(t.id).note.trim().length >= 5))
  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!f) return
    setBusy(true); setError('')
    try {
      const r = await call<{ record_ref: string; defects: { task_id: string; incident: string; existing: boolean }[] }>(`/rsfp/items/${item}/inspections`, {
        sop_id: f.sop_id, results: f.tasks.map((t) => { const a = get(t.id); const bad = a.result === 'defect'
          return { task_id: t.id, result: a.result, note: a.note.trim() || null, severity: bad ? a.severity : null, assignee: bad && a.assignee ? a.assignee : null } }) })
      const failed: string[] = []
      for (const x of r.defects) { const file = get(x.task_id).photo; if (file) await photo(x.incident, file).catch(() => failed.push(x.incident)) }
      done(`${r.record_ref} sent for engineer review.${r.defects.map((x) => ` ${x.existing ? 'Added to' : 'Opened'} ${x.incident}.`).join('')}${failed.length ? ` Photo upload failed for ${failed.join(', ')}: add it on the incident.` : ''}`)
    } catch (x) { setError((x as Error).message); setBusy(false) }
  }
  return (
    <form onSubmit={save} className="space-y-3 rounded-xl border border-water-200 bg-water-50/40 p-4">
      <label className="block max-w-md text-xs text-slate-500">Equipment<select className={input} value={item} onChange={(e) => { setItem(e.target.value); setAnswers({}); setError('') }}><option value="">Choose</option>{d.items.map((i) => <option key={i.id} value={i.id}>{i.name} · due {i.next_due}</option>)}</select></label>
      {form.error && item && <Notice kind="error">{form.error}</Notice>}
      {item && form.loading && <Loading />}
      {f && <>
        <p className="text-slate-500">{f.asset ?? 'No registry asset'} · {f.sop} · operator, date and time are recorded automatically</p>
        <Readings rows={f.readings} />
        {f.tasks.map((t) => {
          const a = get(t.id)
          return (
            <fieldset key={t.id} className="rounded-lg border border-slate-200 bg-white p-3">
              <p className="text-ink">{t.text}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">{Object.entries(RESULT).map(([k, l]) => <button key={k} type="button" aria-pressed={a.result === k} onClick={() => set(t.id, { result: k })} className={`rounded-full border px-3 py-1 text-[12px] ${a.result !== k ? 'border-slate-200 text-slate-600' : k === 'defect' ? 'border-red-600 bg-red-50 text-red-700' : k === 'normal' ? 'border-emerald-600 bg-emerald-50 text-emerald-700' : 'border-slate-500 bg-slate-100 text-slate-700'}`}>{l}</button>)}</div>
              {a.result === 'defect' && (
                <div className="mt-2 grid gap-2 text-xs text-slate-500 sm:grid-cols-3">
                  <label className="sm:col-span-3">What did you observe?<textarea required minLength={5} rows={2} className={input} value={a.note} onChange={(e) => set(t.id, { note: e.target.value })} /></label>
                  <label>Severity<select className={input} value={a.severity} onChange={(e) => set(t.id, { severity: e.target.value })}>{['low', 'medium', 'high', 'critical'].map((s) => <option key={s}>{s}</option>)}</select></label>
                  <label>Assign to<select className={input} value={a.assignee} onChange={(e) => set(t.id, { assignee: e.target.value })}><option value="">Default engineer</option>{d.options.assignees.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
                  <label>Photo<input type="file" accept="image/jpeg,image/png,image/webp,application/pdf" capture="environment" className={input} onChange={(e) => set(t.id, { photo: e.target.files?.[0] ?? null })} /></label>
                </div>
              )}
            </fieldset>
          )
        })}
      </>}
      {error && <Notice kind="error">{error}</Notice>}
      <div className="flex gap-2"><button className={primary} disabled={!ready || busy}>Submit inspection</button><button type="button" className={secondary} onClick={close}>Cancel</button></div>
    </form>
  )
}

function Setup({ site, d, done, close }: { site: string; d: Data; done: (message: string) => void; close: () => void }) {
  const [schedule, setSchedule] = useState('')
  const [error, setError] = useState('')
  const select = (name: string, label: string, options: Option[], none: string, required = false) => <label>{label}<select name={name} required={required} className={input}><option value="">{none}</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
  return (
    <form className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-500 sm:grid-cols-3" onSubmit={async (e) => {
      e.preventDefault()
      const v = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
      try {
        await call(`/rsfp/${site}/items`, { name: v.name, category: v.category, sop_family: v.sop_family, device: v.device || null, filter_id: v.filter_id || null,
          schedule_id: schedule || null, interval_days: v.interval_days ? Number(v.interval_days) : null, next_due: v.next_due || null })
        done('Equipment added.')
      } catch (x) { setError((x as Error).message) }
    }}>
      <label>Name<input name="name" required minLength={2} className={input} /></label>
      <label>Check type<select name="category" className={input}>{CATEGORIES.map((c) => <option key={c} value={c}>{c.replace('_', ' ')}</option>)}</select></label>
      {select('sop_family', 'Approved SOP', d.options.sops, 'Choose', true)}
      {select('device', 'Registry asset', d.options.devices, 'None')}
      {select('filter_id', 'Filter (for its sensors)', d.options.filters, 'None')}
      <label>Existing schedule<select className={input} value={schedule} onChange={(e) => setSchedule(e.target.value)}><option value="">Create a new one</option>{d.options.schedules.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
      {!schedule && <><label>Inspect every (days, as the SOP states)<input name="interval_days" type="number" min="1" required className={input} /></label><label>First due<input name="next_due" type="date" required className={input} /></label></>}
      {!d.options.sops.length && <p className="col-span-full text-amber-600">No approved SOP yet. Approve one in Incidents → Preventive maintenance → SOP Library.</p>}
      {error && <div className="col-span-full"><Notice kind="error">{error}</Notice></div>}
      <div className="col-span-full flex gap-2"><button className={primary}>Save</button><button type="button" className={secondary} onClick={close}>Cancel</button></div>
    </form>
  )
}

export function RsfpInspections({ site }: { site: string }) {
  const [version, setVersion] = useState(0)
  const [panel, setPanel] = useState<'' | 'new' | 'setup'>('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const { data: d, error: failed } = useLoad(() => call<Data>(`/rsfp/${site}`), `${site}:${version}`, 60_000)
  if (!d) return failed ? <Notice kind="error">{failed}</Notice> : <Loading />
  const done = (m: string) => { setMessage(m); setPanel(''); setVersion((v) => v + 1) }
  const review = async (record: string, approve: boolean) => {
    const note = approve ? null : window.prompt('What needs correcting?')
    if (!approve && !note) return
    try { await call(`/records/${record}/review`, { approve, note }); setError(''); done(`${record} ${approve ? 'approved' : 'rejected'}.`) } catch (e) { setError((e as Error).message) }
  }
  const cards = [['Completed Inspections', d.summary.completed, 'text-emerald-700'], ['Pending Inspections', d.summary.pending, 'text-amber-600'], ['Open Defects', d.summary.open, 'text-red-700'], ['Resolved Defects', d.summary.resolved, 'text-slate-700']] as const
  return (
    <div className="space-y-4 text-[13px]">
      {message && <Notice kind="warn">{message}</Notice>}
      {(error || failed) && <Notice kind="error">{error || failed}</Notice>}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{cards.map(([l, n, c]) => <div key={l} className="rounded-lg border border-slate-200 p-3"><p className="text-slate-500">{l}</p><p className={`text-2xl font-semibold ${c}`}>{n}</p></div>)}</div>
      <div className="flex flex-wrap gap-2">
        {d.can.record && <button type="button" className={primary} disabled={!d.items.length} onClick={() => setPanel('new')}>New Inspection</button>}
        {d.can.setup && <button type="button" className={secondary} onClick={() => setPanel('setup')}>Add equipment</button>}
      </div>
      {panel === 'new' && <NewInspection d={d} done={done} close={() => setPanel('')} />}
      {panel === 'setup' && <Setup site={site} d={d} done={done} close={() => setPanel('')} />}

      <div>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{d.items.map((i) => (
          <div key={i.id} className="rounded-lg border border-slate-200 p-3">
            <p className="flex items-center gap-2 font-semibold text-ink"><span className={`h-3 w-3 rounded-full ${DOT[i.colour]}`} aria-hidden />{i.name}</p>
            <p className="text-slate-600">{i.status}</p><p className="text-[12px] text-slate-500">{i.category.replace('_', ' ')} · next due {i.next_due} · {i.schedule}</p>
          </div>))}</div>
        {!d.items.length && <p className="text-slate-500">No equipment set up yet.</p>}
        <p className="mt-2 flex flex-wrap gap-x-4 text-[12px] text-slate-500">{(Object.keys(DOT) as Colour[]).map((c) => <span key={c} className="flex items-center gap-1.5"><span className={`h-2.5 w-2.5 rounded-full ${DOT[c]}`} />{LEGEND[c]}</span>)}</p>
      </div>

      {d.defects.length > 0 && <div>
        <h4 className="mb-1 font-semibold text-ink">Defects</h4>
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">{d.defects.map((x) => (
          <li key={x.id}><Link to={`/incidents/${x.incident}`} className="flex flex-wrap items-center gap-2 px-3 py-2 hover:bg-water-50">
            <span className={`h-2.5 w-2.5 rounded-full ${x.status === 'closed' ? 'bg-emerald-500' : 'bg-red-600'}`} /><b className="text-water-700">{x.incident}</b><span className="flex-1">{x.item}: {x.task_text}</span>
            <span className="text-[12px] text-slate-500">{x.severity} · {x.status.replace('_', ' ')} · {x.assigned_to ?? 'unassigned'} · {x.evidence} evidence · {x.spares} spare issue(s)</span></Link></li>))}</ul>
      </div>}

      <div>
        <h4 className="mb-1 font-semibold text-ink">Inspection history</h4>
        {!d.history.length && <p className="text-slate-500">No inspections yet.</p>}
        {d.history.map((h) => (
          <details key={h.id} className="border-b border-slate-100 py-2">
            <summary className="cursor-pointer">{formatIST(h.at)} · <b>{h.item}</b> · {h.operator} · {h.review_status === 'submitted' ? 'Awaiting review' : h.review_status === 'approved' ? `Approved by ${h.reviewed_by}` : `Rejected by ${h.reviewed_by}`}</summary>
            <div className="mt-2 space-y-1.5 pl-4">
              <p className="text-slate-500">{h.record} · checklist {h.sop}{h.review_note && ` · ${h.review_note}`}</p>
              {h.findings.map((f, n) => <p key={n}>{f.task}: <b>{RESULT[f.result]}</b>{f.note && ` — ${f.note}`} {f.incident && <Link className="text-water-700 underline" to={`/incidents/${f.incident}`}>{f.incident}</Link>}</p>)}
              <p className="font-medium">Sensor readings at the time</p><Readings rows={h.readings} />
              {d.can.review && h.review_status === 'submitted' && h.operator.toLowerCase() !== d.me.toLowerCase() && <div className="flex gap-2"><button type="button" className={primary} onClick={() => void review(h.record, true)}>Approve</button><button type="button" className={secondary} onClick={() => void review(h.record, false)}>Reject</button></div>}
            </div>
          </details>))}
      </div>
    </div>
  )
}
