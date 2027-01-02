/** Filter Operations & Backwash on the Plant page. Monitoring and records only: nothing here operates equipment. */
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Notice } from './ui'
import { RsfpInspections } from './RsfpInspections'

const SIGNALS = { inlet_valve: 'Inlet valve', outlet_valve: 'Outlet valve', level: 'Water level', head_loss: 'Head-loss', inlet_turbidity: 'Inlet turbidity', outlet_turbidity: 'Outlet turbidity' } as const
type Signal = keyof typeof SIGNALS
type Reading = { value: number; at: string; unit: string | null; stale?: boolean }
type Wash = { ref: string; started_at: string; ended_at: string; minutes: number; observations: string; status: string; recorded_by: string; reviewed_by: string | null; review_note: string | null; has_evidence: boolean; inlet_turbidity_before: Reading | null; inlet_turbidity_after: Reading | null; outlet_turbidity_before: Reading | null; outlet_turbidity_after: Reading | null }
type Filter = { id: string; name: string; head_loss_limit: number | null; backwash_hours: number | null; limit_source: string; sop_id: string; signals: Record<Signal, string>; sop: { title: string; version: number } | null; tasks: { id: string; text: string; kind: string }[]; checks: { operator: string; shift: string; sand_bed: string; media: string; observations: string | null; at: string }[]; incidents: { ref: string; title: string }[]; history: Wash[]; readings: Record<Signal, Reading | null>; mapped: Record<Signal, boolean>; last_backwash: string | null; due_at: string | null; state: keyof typeof STATE }
type Data = { filters: Filter[]; options: { sops: { id: string; label: string }[]; tags: { id: string; label: string }[] }; can: { configure: boolean; record: boolean; review: boolean; name: string } }

const STATE = { normal: ['Normal', 'ok'], review: ['Review Required', 'due_soon'], overdue: ['Overdue', 'breached'], awaiting: ['Awaiting Verification', 'due_soon'], no_data: ['No Data', 'none'] } as const
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const primary = 'rounded-lg bg-navy px-3.5 py-2 text-[13px] font-semibold text-white disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700'

async function call(path: string, method = 'GET', body?: unknown) {
  const res = await fetch(`/api/v1/maintenance/filters${path}`, { method, body: body ? JSON.stringify(body) : undefined, headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (res.ok) return res
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : d?.[0] ? `${d[0].loc?.[1] ?? 'Value'}: ${d[0].msg}` : `Request failed (${res.status})`)
}
const show = (f: Filter, s: Signal) => {
  const r = f.readings[s]
  if (!f.mapped[s]) return { value: 'Sensor not available', note: '' }
  if (!r) return { value: 'No reading', note: '' }
  return { value: `${Number(r.value.toFixed(2))} ${r.unit ?? ''}`, note: `${formatIST(r.at)}${r.stale ? ' · stale' : ''}` }
}
const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)

export function FilterOps({ site }: { site: string }) {
  const [version, setVersion] = useState(0)
  const [tab, setTab] = useState<'ops' | 'inspect'>('ops')
  const [picked, setPicked] = useState('')
  const [panel, setPanel] = useState<'' | 'backwash' | 'check' | 'setup' | 'new'>('')
  const [error, setError] = useState('')
  const { data: d, error: failed } = useLoad(() => call(`?site=${site}`).then((r) => r.json() as Promise<Data>), `filters-${site}-${version}`, 60_000)
  const f = d?.filters.find((x) => x.id === picked) ?? d?.filters[0]
  const run = async (fn: () => Promise<unknown>) => {
    setError('')
    try { await fn(); setPanel(''); setVersion((v) => v + 1) } catch (e) { setError((e as Error).message) }
  }

  return (
    <Card className="mt-5" title="Filter Operations & Backwash" action={d?.can.configure && <button type="button" className={secondary} onClick={() => setPanel('new')}>Add filter</button>}>
      <div role="tablist" className="mb-3 flex gap-1 border-b border-slate-200 text-[13px] font-semibold">
        {([['ops', 'Operations'], ['inspect', 'Inspections & Defects']] as const).map(([k, l]) => <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => setTab(k)} className={`px-3 pb-2 ${tab === k ? 'border-b-2 border-navy text-navy' : 'text-slate-500'}`}>{l}</button>)}
      </div>
      {tab === 'inspect' && <RsfpInspections site={site} />}
      <div className={tab === 'ops' ? 'space-y-3 text-[13px]' : 'hidden'}>
        {(error || failed) && <Notice kind="error">{error || failed}</Notice>}
        {d && !f && <p className="text-slate-500">No filters are set up yet. Each filter needs an approved SOP.</p>}
        {d && f && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {d.filters.map((x) => <button key={x.id} type="button" aria-pressed={x.id === f.id} className={x.id === f.id ? primary : secondary} onClick={() => { setPicked(x.id); setPanel('') }}>{x.name}</button>)}
              <span className="flex-1" />
              {d.can.record && <button type="button" className={primary} onClick={() => setPanel('backwash')}>Record Backwash</button>}
              {d.can.record && <button type="button" className={secondary} onClick={() => setPanel('check')}>Operating checklist</button>}
              {d.can.configure && <button type="button" className={secondary} onClick={() => setPanel('setup')}>Filter setup</button>}
            </div>
            <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
              <div className="rounded-lg border border-slate-200 p-3"><dt className="text-slate-500">Filter Status</dt><dd className="mt-1"><Badge status={STATE[f.state][1]} label={STATE[f.state][0]} /></dd></div>
              {(['head_loss', 'inlet_turbidity', 'outlet_turbidity'] as const).map((s) => (
                <div key={s} className="rounded-lg border border-slate-200 p-3"><dt className="text-slate-500">{SIGNALS[s]}</dt><dd className="font-semibold text-ink">{show(f, s).value}</dd><dd className="text-[11px] text-slate-500">{show(f, s).note}</dd></div>
              ))}
              <div className="rounded-lg border border-slate-200 p-3"><dt className="text-slate-500">Last Backwash</dt><dd className="font-semibold text-ink">{f.last_backwash ? formatIST(f.last_backwash) : 'Never recorded'}</dd><dd className="text-[11px] text-slate-500">{f.due_at ? `Next due ${formatIST(f.due_at)}` : ''}</dd></div>
            </dl>
            <p className="text-slate-600">{(['inlet_valve', 'outlet_valve', 'level'] as const).map((s) => `${SIGNALS[s]}: ${show(f, s).value}${show(f, s).note && ` (${show(f, s).note})`}`).join(' · ')}</p>
            <p className="text-slate-500">SOP: {f.sop ? `${f.sop.title} v${f.sop.version}` : 'no approved version'} · head-loss limit {f.head_loss_limit ?? 'not set'} · backwash every {f.backwash_hours ? `${f.backwash_hours} h` : 'not set'} · from {f.limit_source}</p>
            {f.incidents.map((i) => <p key={i.ref}><Link className="font-semibold text-red-700 underline" to={`/incidents/${i.ref}`}>{i.ref}</Link> {i.title}</p>)}
          </>
        )}

        {d && panel === 'new' && <Setup site={site} d={d} run={run} close={() => setPanel('')} />}
        {d && f && panel === 'setup' && <Setup key={f.id} site={site} d={d} filter={f} run={run} close={() => setPanel('')} />}
        {f && panel === 'check' && <Checklist key={f.id} f={f} run={run} close={() => setPanel('')} />}
        {f && panel === 'backwash' && <Record key={f.id} f={f} run={run} close={() => setPanel('')} />}

        {d && f && (
          <>
            <Trends f={f} />
            <div className="overflow-x-auto">
              <p className="font-semibold text-ink">Backwash history</p>
              {!f.history.length ? <p className="text-slate-500">No backwash recorded yet.</p> : (
                <table className="w-full text-[12px]">
                  <thead className="text-left text-slate-500"><tr>{['Date', 'Operator', 'Minutes', 'Inlet turbidity before → after', 'Outlet turbidity before → after', 'Status', ''].map((h) => <th key={h} className="py-1 pr-3">{h}</th>)}</tr></thead>
                  <tbody>{f.history.map((h) => (
                    <tr key={h.ref} className="border-t border-slate-100 align-top">
                      <td className="py-1.5 pr-3">{formatIST(h.started_at)}<div className="text-slate-400">{h.ref} · {h.observations}</div></td>
                      <td className="pr-3">{h.recorded_by}</td><td className="pr-3">{h.minutes}</td>
                      <td className="pr-3">{h.inlet_turbidity_before?.value ?? 'n/a'} → {h.inlet_turbidity_after?.value ?? 'n/a'}</td>
                      <td className="pr-3">{h.outlet_turbidity_before?.value ?? 'n/a'} → {h.outlet_turbidity_after?.value ?? 'n/a'}</td>
                      <td className="pr-3">{h.status === 'submitted' ? 'Awaiting Verification' : `${h.status} by ${h.reviewed_by}`}{h.review_note && `: ${h.review_note}`}</td>
                      <td className="whitespace-nowrap">
                        {h.has_evidence && <button type="button" className="underline" onClick={() => void call(`/backwashes/${h.ref}/evidence`).then((r) => r.blob()).then((b) => { const url = URL.createObjectURL(b); Object.assign(document.createElement('a'), { href: url, download: h.ref }).click(); URL.revokeObjectURL(url) })}>Evidence</button>}
                        {h.status === 'submitted' && d.can.review && h.recorded_by !== d.can.name && <>
                          <button type="button" className={`${primary} ml-2`} onClick={() => window.confirm(`Approve ${h.ref}?`) && void run(() => call(`/backwashes/${h.ref}/review`, 'POST', { approve: true }))}>Approve</button>
                          <button type="button" className={`${secondary} ml-1`} onClick={() => { const note = window.prompt('Why is it rejected?'); if (note) void run(() => call(`/backwashes/${h.ref}/review`, 'POST', { approve: false, note })) }}>Reject</button>
                        </>}
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
              )}
              {f.checks[0] && <p className="mt-2 text-slate-500">Last checklist: {formatIST(f.checks[0].at)} by {f.checks[0].operator} ({f.checks[0].shift}) · sand bed {f.checks[0].sand_bed} · media {f.checks[0].media}</p>}
            </div>
          </>
        )}
      </div>
    </Card>
  )
}

function Trends({ f }: { f: Filter }) {
  const [hours, setHours] = useState(24)
  const { data } = useLoad(() => call(`/${f.id}/trend?hours=${hours}`).then((r) => r.json() as Promise<Record<string, number | string>[]>), `trend-${f.id}-${hours}`)
  const chart = (title: string, lines: [Signal, string][]) => (
    <figure>
      <figcaption className="font-medium text-ink">{title} {f.readings[lines[0][0]]?.unit && `(${f.readings[lines[0][0]]!.unit})`}</figcaption>
      {!data?.some((p) => lines.some(([k]) => p[k] !== undefined)) ? <p className="py-8 text-center text-slate-500">{lines.some(([k]) => f.mapped[k]) ? 'No readings in this period.' : 'Sensor not available'}</p> : (
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={data}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="at" tickFormatter={(v: string) => formatIST(v)} minTickGap={50} /><YAxis width={40} /><Tooltip labelFormatter={(v) => formatIST(String(v))} /><Legend />
            {lines.map(([k, color]) => <Line key={k} dataKey={k} name={SIGNALS[k]} stroke={color} dot={false} connectNulls={false} />)}</LineChart>
        </ResponsiveContainer>
      )}
    </figure>
  )
  return (
    <div>
      <div className="flex gap-2">{[[24, '24 hours'], [168, '7 days'], [720, '30 days']].map(([h, l]) => <button key={h} type="button" aria-pressed={hours === h} className={hours === h ? primary : secondary} onClick={() => setHours(Number(h))}>{l}</button>)}</div>
      <div className="mt-2 grid gap-3 md:grid-cols-2">{chart('Turbidity', [['inlet_turbidity', '#94A3B8'], ['outlet_turbidity', '#2563EB']])}{chart('Head-loss', [['head_loss', '#D97706']])}</div>
    </div>
  )
}

type Run = (f: () => Promise<unknown>) => Promise<void>
const values = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); return Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string> }
const buttons = (close: () => void) => <div className="col-span-full flex gap-2"><button className={primary}>Save</button><button type="button" className={secondary} onClick={close}>Cancel</button></div>
const grid = 'grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-3'

function Setup({ site, d, filter, run, close }: { site: string; d: Data; filter?: Filter; run: Run; close: () => void }) {
  return (
    <form className={grid} onSubmit={(e) => { const v = values(e); void run(() => call(filter ? `/${filter.id}` : '', filter ? 'PUT' : 'POST', { ...v, site, head_loss_limit: v.head_loss_limit ? Number(v.head_loss_limit) : null, backwash_hours: v.backwash_hours ? Number(v.backwash_hours) : null, ...Object.fromEntries(Object.keys(SIGNALS).map((s) => [s, v[s] || null])) })) }}>
      <label>Filter name<input name="name" required defaultValue={filter?.name} className={input} /></label>
      <label>Approved SOP<select name="sop_id" required defaultValue={filter?.sop_id ?? ''} className={input}><option value="" disabled>Choose…</option>{d.options.sops.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select></label>
      <label>SOP page or clause for these limits<input name="limit_source" required defaultValue={filter?.limit_source} className={input} /></label>
      <label>Head-loss limit (sensor's unit)<input type="number" step="any" min="0" name="head_loss_limit" defaultValue={filter?.head_loss_limit ?? ''} className={input} /></label>
      <label>Backwash every (hours)<input type="number" min="1" max="720" name="backwash_hours" defaultValue={filter?.backwash_hours ?? ''} className={input} /></label>
      {Object.entries(SIGNALS).map(([k, label]) => <label key={k}>{label} sensor<select name={k} defaultValue={filter?.signals[k as Signal] ?? ''} className={input}><option value="">Sensor not available</option>{d.options.tags.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</select></label>)}
      {buttons(close)}
    </form>
  )
}

function Checklist({ f, run, close }: { f: Filter; run: Run; close: () => void }) {
  const [done, setDone] = useState<string[]>([])
  const hour = new Date().getHours()
  return (
    <form className={grid} onSubmit={(e) => { const v = values(e); void run(() => call(`/${f.id}/checks`, 'POST', { ...v, observations: v.observations || null, done_tasks: done })) }}>
      <p className="col-span-full text-slate-500">Operator and time are recorded automatically.</p>
      {f.tasks.map((t) => <label key={t.id} className="col-span-full flex gap-2"><input type="checkbox" checked={done.includes(t.id)} onChange={() => setDone(done.includes(t.id) ? done.filter((x) => x !== t.id) : [...done, t.id])} />{t.text}</label>)}
      <label>Shift<select name="shift" defaultValue={hour >= 6 && hour < 14 ? 'morning' : hour >= 14 && hour < 22 ? 'afternoon' : 'night'} className={input}><option value="morning">Morning</option><option value="afternoon">Afternoon</option><option value="night">Night</option></select></label>
      <label>Sand bed condition<select name="sand_bed" required defaultValue="" className={input}><option value="" disabled>Choose…</option><option value="good">Good</option><option value="attention">Needs attention</option></select></label>
      <label>Media condition<select name="media" required defaultValue="" className={input}><option value="" disabled>Choose…</option><option value="good">Good</option><option value="attention">Needs attention</option></select></label>
      <label className="col-span-full">Observations<input name="observations" className={input} /></label>
      {buttons(close)}
    </form>
  )
}

function Record({ f, run, close }: { f: Filter; run: Run; close: () => void }) {
  const [file, setFile] = useState<File | null>(null)
  const now = local(new Date())
  const read = (x: File) => new Promise<string>((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(',')[1]); r.onerror = () => bad(new Error('The file could not be read')); r.readAsDataURL(x) })
  return (
    <form className={grid} onSubmit={(e) => { const v = values(e); void run(async () => call(`/${f.id}/backwashes`, 'POST', { started_at: new Date(v.started_at).toISOString(), ended_at: new Date(v.ended_at).toISOString(), observations: v.observations, evidence: file ? await read(file) : null })) }}>
      <label>Start time<input type="datetime-local" name="started_at" required max={now} className={input} /></label>
      <label>End time<input type="datetime-local" name="ended_at" required max={now} defaultValue={now} className={input} /></label>
      <label>Evidence (photo or PDF)<input type="file" accept="image/jpeg,image/png,application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className={input} /></label>
      <label className="col-span-full">Observations<input name="observations" required minLength={3} className={input} /></label>
      {buttons(close)}
    </form>
  )
}
