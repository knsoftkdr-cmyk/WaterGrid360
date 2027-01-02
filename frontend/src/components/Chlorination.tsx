/** Chlorination System on the Plant page: status, trend, pending actions and the evidence behind them. */
import { SpareParts } from './SpareParts'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Activity, FlaskConical, Settings, Wrench } from 'lucide-react'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Loading, Notice } from './ui'

type State = 'normal' | 'attention' | 'pending' | 'no_data' | 'invalid'
type Data = {
  cards: Record<'equipment' | 'reading' | 'maintenance' | 'frc', { state: State; text: string }>
  analyser: { at: string | null; value: number | null; validity: string; calibration: string } | null; limit: { min: number | null; max: number | null; standard: string } | null
  units: { id: string; name: string; serial_no: string | null; installation_ref: string; installed_on: string; approved_by: string | null; schedule_ref: string | null; next_due: string | null; last_done_on: string | null; frc_interval_hours: number | null }[]
  records: { id: string; kind: string; happened_at: string; working: boolean | null; quantity: number | null; quantity_unit: string | null; chemical: string | null; note: string; recorded_by: string; verified_by: string | null; sop: string | null; incident: string | null; retest?: { code: string; value: number; outcome: string } | null }[]
  tests: { code: string; source: string; collected_at: string; value: number; outcome: string }[]
  incidents: { ref: string; title: string; status: string }[]
  actions: { issue: string; text: string; state: State; incident: string | null }[]
  sops: { id: string; title: string; reference: string; approved_by: string | null }[]
  schedules: { id: string; ref: string; title: string }[]
  can: { record: boolean; approve: boolean }
}

const STATE: Record<State, [string, string, string]> = {
  normal: ['Normal', 'ok', 'border-emerald-300'], attention: ['Attention Required', 'breached', 'border-red-300'],
  pending: ['Verification Pending', 'due_soon', 'border-amber-300'], no_data: ['No Data', 'none', 'border-slate-300'],
  invalid: ['Invalid Data', 'breached', 'border-red-300'],
}
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const link = 'text-sm font-medium text-water-700 hover:underline'
const primary = 'rounded-lg bg-water-400 px-3.5 py-2 text-sm font-semibold text-navy disabled:opacity-50'

async function call(path: string, body?: unknown) {
  const res = await fetch(`/api/v1/chlorination${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (res.ok) return res.json()
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : (d?.[0]?.msg ?? `Request failed (${res.status})`))
}

function Form({ title, save, done, children }: { title: string; save: (v: Record<string, string>) => Promise<unknown>; done: () => void; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!open) return <button type="button" className={link} onClick={() => setOpen(true)}>+ {title}</button>
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    setBusy(true); setError('')
    try { await save(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>); setOpen(false); done() } catch (x) { setError((x as Error).message) } finally { setBusy(false) }
  }
  return (
    <form onSubmit={submit} className="grid w-full gap-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-500 sm:grid-cols-2 lg:grid-cols-3">
      {children}
      {error && <div className="col-span-full"><Notice kind="error">{error}</Notice></div>}
      <div className="col-span-full flex gap-3"><button className={primary} disabled={busy}>{title}</button><button type="button" className={link} onClick={() => setOpen(false)}>Cancel</button></div>
    </form>
  )
}

type Point = { at: string; value: number | null; low: number | null; high: number | null; reliable: number; unreliable: number }
type View = 'hourly' | 'daily' | 'monthly'
const FREQUENCY: Record<View, string> = { hourly: 'one point per hour', daily: 'one point per day', monthly: 'one point per month' }
const STEP: Record<View, Intl.DateTimeFormatOptions> = { hourly: { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }, daily: { day: '2-digit', month: 'short', year: 'numeric' }, monthly: { month: 'short', year: 'numeric' } }

function Trend({ site, data, version }: { site: string; data: Data; version: number }) {
  const [view, setView] = useState<View>('hourly')
  const [range, setRange] = useState({ start: '', end: '' })
  const [hover, setHover] = useState<Point | null>(null)
  const query = new URLSearchParams({ view, ...(range.start && { start: range.start }), ...(range.end && { end: range.end }) }).toString()
  const { data: t, error } = useLoad<{ view: View; start: string; end: string; points: Point[] }>(() => call(`/${site}/trend?${query}`), `${site}:${query}:${version}`, 60_000)
  const { min, max } = data.limit ?? { min: null, max: null }
  const points = t && t.view === view ? t.points : []
  const shown = points.filter((p) => p.value !== null)
  const top = Math.ceil(Math.max(max ?? 0, ...shown.map((p) => p.high!)) * 1.2 * 10) / 10 || 1
  const W = 800, L = 52, R = 790, B = 190
  const x = (i: number) => L + 6 + (points.length > 1 ? (i / (points.length - 1)) * (R - L - 12) : (R - L) / 2)
  const y = (v: number) => B - (v / top) * (B - 12)
  const band = (R - L - 12) / Math.max(points.length - 1, 1)
  const outside = (p: Point) => p.value !== null && ((min !== null && p.low! < min) || (max !== null && p.high! > max))
  const label = (p: Point) => new Date(p.at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', ...STEP[view] })
  const quality = (p: Point) => [
    !p.reliable && !p.unreliable ? 'Missing data' : !p.reliable ? 'Unreliable readings only' : outside(p) ? 'Outside configured limits' : 'Valid, within limits',
    p.reliable ? `${p.reliable} reliable` : '', p.unreliable ? `${p.unreliable} unreliable` : '',
  ].filter(Boolean).join(' · ')
  const missing = points.filter((p) => !p.reliable && !p.unreliable).length
  const old = data.analyser && (data.analyser.validity === 'stale' || data.analyser.validity === 'no_data')

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[15px] font-semibold text-ink">Chlorine Level Trend</h4>
        <div className="flex rounded-lg border border-slate-200 p-0.5 text-[12.5px]" role="group" aria-label="View">
          {(['hourly', 'daily', 'monthly'] as const).map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => { setView(v); setRange({ start: '', end: '' }); setHover(null) }}
              className={`rounded-md px-3 py-1 capitalize ${view === v ? 'bg-water-400 font-semibold text-navy' : 'text-slate-600'}`}>{v}</button>
          ))}
        </div>
      </div>
      <div className="my-2 flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
        <label>From <input type="date" className="rounded-md border border-slate-200 px-2 py-1" value={range.start || t?.start || ''} onChange={(e) => setRange({ start: e.target.value, end: range.end || t?.end || '' })} /></label>
        <label>To <input type="date" className="rounded-md border border-slate-200 px-2 py-1" value={range.end || t?.end || ''} onChange={(e) => setRange({ start: range.start || t?.start || '', end: e.target.value })} /></label>
        <span>Frequency: {FREQUENCY[view]} (average of reliable readings)</span>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      {old && <Notice kind="warn">Readings are outdated{data.analyser?.at ? `: the last one was ${formatIST(data.analyser.at)}` : ''}. The chart is not the current condition.</Notice>}
      {data.analyser && data.analyser.calibration !== 'approved' && <p className="text-[12px] text-amber-600">Analyser calibration is not approved, so plotted values are not verified.</p>}
      {!t ? <Loading /> : !shown.length && !points.some((p) => p.unreliable) ? <p className="py-8 text-center text-sm text-slate-500">No data: there are no sensor readings in this range.</p> : (
        <div className="overflow-x-auto">
          <svg viewBox={`0 0 ${W} 232`} className="w-full min-w-[560px]" role="img" aria-label="Chlorine level over time" onMouseLeave={() => setHover(null)}>
            {points.map((p, i) => !p.reliable && !p.unreliable && <rect key={p.at} x={x(i) - band / 2} y="12" width={band} height={B - 12} fill="#e2e8f0" opacity="0.6" />)}
            {[0, 0.25, 0.5, 0.75, 1].map((f) => <g key={f}><line x1={L} x2={R} y1={y(top * f)} y2={y(top * f)} stroke="#f1f5f9" /><text x={L - 6} y={y(top * f) + 3} fontSize="10" textAnchor="end" fill="#64748b">{(top * f).toFixed(2)}</text></g>)}
            <line x1={L} x2={L} y1="12" y2={B} stroke="#94a3b8" /><line x1={L} x2={R} y1={B} y2={B} stroke="#94a3b8" />
            {[min, max].map((v) => v !== null && <g key={v}><line x1={L} x2={R} y1={y(v)} y2={y(v)} stroke="#ea580c" strokeWidth="1.5" strokeDasharray="6 4" /><text x={R} y={y(v) - 3} fontSize="10" textAnchor="end" fill="#c2410c">{v === min ? 'Lower' : 'Upper'} {v}</text></g>)}
            {points.map((p, i) => i > 0 && p.value !== null && points[i - 1].value !== null && <line key={p.at} x1={x(i - 1)} y1={y(points[i - 1].value!)} x2={x(i)} y2={y(p.value)} stroke="#2563eb" strokeWidth="2" />)}
            {points.map((p, i) => p.value !== null && <circle key={p.at} cx={x(i)} cy={y(p.value)} r={outside(p) ? 4 : 2.5} fill={outside(p) ? '#dc2626' : '#2563eb'} />)}
            {points.map((p, i) => p.unreliable > 0 && <text key={p.at} x={x(i)} y={B - 3} fontSize="13" fontWeight="700" textAnchor="middle" fill="#475569">×</text>)}
            {[0, 0.25, 0.5, 0.75, 1].map((f) => Math.round((points.length - 1) * f)).filter((i, n, a) => i >= 0 && a.indexOf(i) === n).map((i) => <text key={i} x={x(i)} y={B + 14} fontSize="10" fill="#64748b" textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}>{label(points[i])}</text>)}
            <text x={(L + R) / 2} y="228" fontSize="11" textAnchor="middle" fill="#334155">Date &amp; Time (IST)</text>
            <text transform="translate(12 101) rotate(-90)" fontSize="11" textAnchor="middle" fill="#334155">Chlorine (mg/L)</text>
            {points.map((p, i) => <rect key={p.at} x={x(i) - band / 2} y="12" width={band} height={B - 12} fill="transparent" tabIndex={-1} onMouseEnter={() => setHover(p)} onClick={() => setHover(p)} />)}
            {hover && points.includes(hover) && <line x1={x(points.indexOf(hover))} x2={x(points.indexOf(hover))} y1="12" y2={B} stroke="#94a3b8" strokeDasharray="2 3" pointerEvents="none" />}
          </svg>
        </div>
      )}
      <p className="min-h-5 text-[12.5px] text-ink" aria-live="polite">
        {hover && points.includes(hover)
          ? <><b>{label(hover)}</b> · {hover.value === null ? 'no value' : `${hover.value.toFixed(2)} mg/L${view !== 'hourly' || hover.low !== hover.high ? ` (range ${hover.low}–${hover.high})` : ''}`} · {quality(hover)}</>
          : <span className="text-slate-400">Point at the chart to see a value.</span>}
      </p>
      <ul className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-slate-600">
        <li><span className="mr-1.5 inline-block h-0.5 w-5 bg-blue-600 align-middle" />Valid readings within configured limits</li>
        <li><span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-full bg-red-600 align-middle" />Outside configured limits</li>
        <li><span className="mr-1.5 inline-block w-5 border-t-2 border-dashed border-orange-600 align-middle" />Configured limits{data.limit && ` (${data.limit.standard})`}</li>
        <li><b className="mr-1.5">×</b>Unreliable sensor readings</li>
        <li><span className="mr-1.5 inline-block h-3 w-3 bg-slate-200 align-middle" />Missing data{missing > 0 && ` (${missing} ${view === 'hourly' ? 'hours' : view === 'daily' ? 'days' : 'months'})`}</li>
      </ul>
    </section>
  )
}

export function Chlorination({ site }: { site: string }) {
  const [version, setVersion] = useState(0)
  const [error, setError] = useState('')
  const { data: d, error: failed } = useLoad<Data>(() => call(`/${site}`), `${site}:${version}`, 60_000)
  const done = () => setVersion((v) => v + 1)
  if (!d) return <Card className="mt-5" title="Chlorination System">{failed ? <Notice kind="error">{failed}</Notice> : <Loading />}</Card>
  const run = async (path: string) => { try { await call(path, {}); setError(''); done() } catch (e) { setError((e as Error).message) } }
  const approve = (what: string, id: string) => d.can.approve && <button type="button" className={link} onClick={() => void run(`/approve/${what}/${id}`)}>Approve</button>
  const record = (v: Record<string, string>, kind: string) => call(`/${site}/records`, {
    kind, happened_at: new Date(v.happened_at).toISOString(), note: v.note, unit_id: v.unit_id || null, working: v.working ? v.working === 'yes' : null,
    quantity: v.quantity ? Number(v.quantity) : null, quantity_unit: v.quantity_unit || null, chemical: v.chemical || null, sop_id: v.sop_id || null, incident_ref: v.incident_ref || null,
  })
  const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16)
  const when = <label>When<input type="datetime-local" name="happened_at" required defaultValue={now} className={input} /></label>
  const unit = <label>Equipment<select name="unit_id" className={input} defaultValue={d.units[0]?.id}><option value="">Not specified</option>{d.units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
  const note = (label: string) => <label>{label}<input name="note" required minLength={3} className={input} /></label>
  const sop = <label>Approved SOP<select name="sop_id" className={input}><option value="">None</option>{d.sops.filter((s) => s.approved_by).map((s) => <option key={s.id} value={s.id}>{s.title} ({s.reference})</option>)}</select></label>
  const section = (title: string, children: ReactNode) => <details className="border-t border-slate-100 py-2 text-[13px]"><summary className="cursor-pointer font-semibold text-ink">{title}</summary><div className="mt-2 space-y-2">{children}</div></details>
  const cards = [['equipment', 'Equipment Status', Settings], ['reading', 'Latest Chlorine Reading', Activity], ['maintenance', 'Maintenance Status', Wrench], ['frc', 'FRC(Free Residual Chlorine) Test Status', FlaskConical]] as const

  return (
    <Card className="mt-5" title="Chlorination System">
      <div className="space-y-4">
        {(error || failed) && <Notice kind="error">{error || failed}</Notice>}
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {cards.map(([key, title, Icon]) => {
            const c = d.cards[key]
            return (
              <div key={key} className={`rounded-xl border-l-4 bg-white p-3 ring-1 ring-slate-200 ${STATE[c.state][2]}`}>
                <p className="flex items-center gap-2 text-xs font-medium text-slate-500"><Icon size={15} />{title}</p>
                <div className="my-1.5"><Badge status={STATE[c.state][1]} label={STATE[c.state][0]} /></div>
                <p className="text-[13px] text-ink">{c.text}</p>
                {key === 'reading' && d.analyser?.at && <p className="text-[11px] text-slate-500">{formatIST(d.analyser.at)}</p>}
              </div>
            )
          })}
        </div>
        <Trend site={site} data={d} version={version} />
        {d.actions.length > 0 && (
          <div>
            <h4 className="mb-1 text-sm font-semibold text-ink">Action Required</h4>
            <ul className="divide-y divide-slate-100 rounded-lg ring-1 ring-slate-200">
              {d.actions.map((a, i) => (
                <li key={`${a.issue}-${i}`} className="flex flex-wrap items-center gap-3 px-3 py-2 text-[13px]">
                  <Badge status={STATE[a.state][1]} label={STATE[a.state][0]} /><span className="flex-1">{a.text}</span>
                  {a.issue === 'maintenance' && <Link className={link} to="/incidents?view=maintenance">Maintenance</Link>}
                  {(a.issue === 'frc' || a.issue === 'reading' || a.issue === 'retest') && <Link className={link} to="/wtp?tab=lab">Laboratory testing</Link>}
                  {a.incident ? <Link className={link} to={`/incidents/${a.incident}`}>{a.incident}</Link>
                    : d.can.record && <button type="button" className={link} onClick={() => void run(`/${site}/incidents/${a.issue}`)}>Raise incident</button>}
                </li>
              ))}
            </ul>
          </div>
        )}
        {d.incidents.length > 0 && <p className="text-[13px]">Open incidents: {d.incidents.map((i) => <Link key={i.ref} className={`${link} mr-3`} to={`/incidents/${i.ref}`}>{i.ref} {i.title}</Link>)}</p>}
        {d.can.record && (
          <div className="flex flex-wrap gap-4">
            <Form title="Record dosing" done={done} save={(v) => record(v, 'dosing')}>
              {when}{unit}<label>Chemical<input name="chemical" required className={input} /></label>
              <label>Quantity actually dosed<input name="quantity" type="number" step="any" min="0" required className={input} /></label>
              <label>Unit<select name="quantity_unit" className={input}><option>kg</option><option>L</option><option>g</option></select></label>{sop}{note('Note')}
            </Form>
            <Form title="Record corrective action" done={done} save={(v) => record(v, 'corrective')}>
              {when}{unit}{sop}
              <label>Incident<select name="incident_ref" className={input}><option value="">None</option>{d.incidents.map((i) => <option key={i.ref}>{i.ref}</option>)}</select></label>
              {note('What was done')}
            </Form>
            {d.units.length > 0 && <Form title="Record function check" done={done} save={(v) => record(v, 'function_check')}>
              {when}<label>Equipment<select name="unit_id" className={input}>{d.units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
              <label>Result<select name="working" className={input}><option value="yes">Working</option><option value="no">Not working</option></select></label>{note('What was checked')}
            </Form>}
          </div>
        )}
        <div>
          {section('Installation details and SOPs', <>
            {d.units.map((u) => <p key={u.id}><b>{u.name}</b> {u.serial_no} · installed {u.installed_on} ({u.installation_ref}) · {u.approved_by ? `approved by ${u.approved_by}` : 'not approved'} · {u.schedule_ref ?? 'no maintenance schedule'}{u.frc_interval_hours && ` · FRC test every ${u.frc_interval_hours} h`} {!u.approved_by && approve('unit', u.id)}</p>)}
            {d.sops.map((s) => <p key={s.id}>SOP: {s.title} ({s.reference}) · {s.approved_by ? `approved by ${s.approved_by}` : 'not approved'} {!s.approved_by && approve('sop', s.id)}</p>)}
            {d.can.approve && <div className="flex flex-wrap gap-4">
              <Form title="Add equipment" done={done} save={(v) => call(`/${site}/units`, { name: v.name, serial_no: v.serial_no || null, installation_ref: v.installation_ref, installed_on: v.installed_on, schedule_id: v.schedule_id || null, frc_interval_hours: v.hours ? Number(v.hours) : null, frc_interval_ref: v.ref || null })}>
                <label>Name<input name="name" required className={input} /></label><label>Serial number<input name="serial_no" className={input} /></label>
                <label>Installation record<input name="installation_ref" required minLength={3} className={input} /></label><label>Installed on<input name="installed_on" type="date" required className={input} /></label>
                <label>Maintenance schedule<select name="schedule_id" className={input}><option value="">None</option>{d.schedules.map((s) => <option key={s.id} value={s.id}>{s.ref} {s.title}</option>)}</select></label>
                <label>FRC test every (hours, if ordered)<input name="hours" type="number" min="1" className={input} /></label><label>Order setting that frequency<input name="ref" className={input} /></label>
              </Form>
              <Form title="Add SOP" done={done} save={(v) => call(`/${site}/sops`, { title: v.title, reference: v.reference })}>
                <label>Title<input name="title" required minLength={3} className={input} /></label><label>Reference<input name="reference" required minLength={3} className={input} /></label>
              </Form>
            </div>}
          </>)}
          {section('Dosing, checks and corrective actions', <>
            {!d.records.length && <p className="text-slate-500">No records.</p>}
            {d.records.map((r) => <p key={r.id}>{formatIST(r.happened_at)} · <b>{r.kind.replace('_', ' ')}</b> by {r.recorded_by}: {r.kind === 'dosing' && `${r.quantity} ${r.quantity_unit} ${r.chemical} · `}{r.kind === 'function_check' && `${r.working ? 'working' : 'not working'} · `}{r.note}{r.sop && ` · SOP ${r.sop}`}{r.incident && ` · ${r.incident}`}
              {r.kind === 'corrective' && (r.retest ? ` · retest ${r.retest.code}: ${r.retest.value} mg/L ${r.retest.outcome}` : ' · retest pending')}
              {r.kind === 'function_check' && (r.verified_by ? ` · verified by ${r.verified_by}` : <> {approve('check', r.id)}</>)}</p>)}
          </>)}
          {section('Maintenance records', <>{d.units.map((u) => <p key={u.id}>{u.name}: {u.schedule_ref ? <>{u.schedule_ref} · last done {u.last_done_on ?? 'never'} · next due {u.next_due}</> : 'no schedule linked'}</p>)}<Link className={link} to="/incidents?view=maintenance">Open maintenance records</Link></>)}
          {section('FRC test evidence', <>{!d.tests.length && <p className="text-slate-500">No approved FRC results.</p>}{d.tests.map((t) => <p key={t.code}>{formatIST(t.collected_at)} · {t.code} ({t.source}) · {t.value} mg/L · {t.outcome}</p>)}</>)}
        </div>
        <SpareParts title="Chlorination spares" query={`site=${encodeURIComponent(site)}`} request={`unit=${d.units[0]?.id ?? ''}`} />
        <p className="text-[11px] text-slate-500">Monitoring and records only. WaterGrid360 does not change dosing or control equipment.</p>
      </div>
    </Card>
  )
}
