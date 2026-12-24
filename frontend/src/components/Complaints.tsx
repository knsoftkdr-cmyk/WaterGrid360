import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, complaints, sla, type Complaint, type ComplaintDetail, type ComplaintStatus, type SlaLevel } from '../api'
import { useAuth, useMe, usePeople } from '../auth'
import { useLoad } from '../hooks'
import { ago, field } from './incidentUi'
import { Notifications } from './Notifications'
import { SlaBadge } from './Sla'
import { Badge, Card, Loading, Notice } from './ui'

const CATEGORY: Record<string, string> = {
  no_supply: 'No water supply', low_pressure: 'Low pressure', water_quality: 'Dirty or smelly water', leakage: 'Pipe or valve leakage',
  pipe_damage: 'Broken pipeline or tap', overflow: 'Tank overflow', other: 'Other',
}
const STATUS: Record<ComplaintStatus, [string, string]> = {
  new: ['delayed', 'New'], assigned: ['none', 'Assigned'], in_progress: ['none', 'In progress'], resolved: ['ok', 'Resolved'], rejected: ['offline', 'Not accepted'],
}
const primary = 'rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy transition hover:bg-water-500 disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[12px] font-medium hover:bg-slate-50 disabled:opacity-50'
const when = (iso: string) => new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })
const EVENT: Record<string, string> = {
  registered: 'Registered by the citizen', assigned: 'Assigned', reassigned: 'Reassigned', in_progress: 'Work started', update: 'Update sent to the citizen',
  resolved: 'Resolved', rejected: 'Not accepted', note: 'Internal note', incident: 'Incident opened',
}

/** Complaints from the public portal: triage, assignment, updates to the citizen, resolution. */
export function Complaints() {
  const me = useMe()
  const { nameOf } = usePeople()
  const [status, setStatus] = useState('open')
  const [mine, setMine] = useState(false)
  const [version, setVersion] = useState(0)
  const [open, setOpen] = useState<string | null>(null)
  const list = useLoad(() => complaints.list({ status, mine }), `${status}|${mine}|${version}`, 60_000)
  const tracked = useLoad(() => sla.items({ kind: 'complaint' }), version, 60_000)
  const changed = () => setVersion((v) => v + 1)

  return (
    <div className="space-y-5">
      <Notifications />
      <Card title="Citizen complaints" action={
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-600">
          <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} className={`${field} !mt-0 !w-auto`}>
            <option value="open">Open</option><option value="new">New</option><option value="assigned">Assigned</option>
            <option value="in_progress">In progress</option><option value="resolved">Resolved</option><option value="rejected">Not accepted</option><option value="">All</option>
          </select>
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} className="accent-water-600" />Assigned to me</label>
        </div>}>
        {list.error ? <Notice kind="error">{list.error}</Notice> : !list.data ? <Loading /> : list.data.length === 0 ? (
          <p className="text-sm text-slate-500">No complaints match. Citizens register them at the public complaint page.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-[13px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-2 pr-3">Complaint</th><th>Citizen</th><th>Priority</th><th>Status</th><th>SLA</th><th>Owner</th><th className="text-right">Received</th></tr>
              </thead>
              <tbody>
                {list.data.map((c) => <Row key={c.ref} c={c} active={open === c.ref} owner={c.assigned_to ? nameOf(c.assigned_to) : null}
                  sla={tracked.data?.find((x) => x.ref === c.ref)?.status} onOpen={() => setOpen(open === c.ref ? null : c.ref)} />)}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {open && <Detail key={open} refNo={open} me={me.username} onChanged={changed} onClose={() => setOpen(null)} />}
    </div>
  )
}

function Row({ c, active, owner, sla: s, onOpen }: { c: Complaint; active: boolean; owner: string | null; sla?: Parameters<typeof SlaBadge>[0]['status']; onOpen: () => void }) {
  return (
    <tr onClick={onOpen} className={`cursor-pointer border-t border-slate-100 align-top hover:bg-slate-50 ${active ? 'bg-water-50/60' : ''}`}>
      <td className="py-2.5 pr-3">
        <div className="font-semibold text-ink">{CATEGORY[c.category]} <span className="font-normal text-slate-500" data-notranslate>· {c.village}</span></div>
        <div className="text-[11px] text-slate-500" data-notranslate>{c.ref}{c.incident_ref ? ` · ${c.incident_ref}` : ''}{c.photos ? ` · ${c.photos} photo${c.photos > 1 ? 's' : ''}` : ''}</div>
      </td>
      <td data-notranslate>{c.name}<div className="text-[11px] text-slate-500">{c.mobile_masked}</div></td>
      <td className="capitalize">{c.priority}</td>
      <td><Badge status={STATUS[c.status][0]} label={STATUS[c.status][1]} /></td>
      <td>{s ? <SlaBadge status={s} /> : <span className="text-slate-300">—</span>}</td>
      <td>{owner ?? <span className="text-slate-400">unassigned</span>}</td>
      <td className="whitespace-nowrap text-right text-slate-500">{ago(c.created_at)}</td>
    </tr>
  )
}

function Photo({ id }: { id: string }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let url: string | null = null
    complaints.photoUrl(id).then((u) => { url = u; setSrc(u) }).catch(() => setSrc(null))
    return () => { if (url) URL.revokeObjectURL(url) }
  }, [id])
  return src ? <a href={src} target="_blank" rel="noopener noreferrer"><img src={src} alt="Photo from the citizen" className="h-24 w-24 rounded-lg object-cover ring-1 ring-slate-200" /></a>
    : <div className="h-24 w-24 animate-pulse rounded-lg bg-slate-100" />
}

function Detail({ refNo, me, onChanged, onClose }: { refNo: string; me: string; onChanged: () => void; onClose: () => void }) {
  const { can } = useAuth()
  const { nameOf } = usePeople()
  const [v, setV] = useState(0)
  const data = useLoad(() => complaints.get(refNo), `${refNo}|${v}`)
  const c = data.data
  const lead = can('incident.assign')
  const mine = !!c && (c.assigned_to ?? '').toLowerCase() === me.toLowerCase()
  const closed = !!c && (c.status === 'resolved' || c.status === 'rejected')
  const done = () => { setV((x) => x + 1); onChanged() }

  return (
    <Card title={`Complaint ${refNo}`} action={<button type="button" className={secondary} onClick={onClose}>Close</button>}>
      {data.error ? <Notice kind="error">{data.error}</Notice> : !c ? <Loading /> : (
        <div className="space-y-5 text-[13px]">
          <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-3">
            <Info label="Citizen">{c.name}</Info>
            <Info label="Mobile">{c.mobile ? <a className="text-water-600 hover:underline" href={`tel:${c.mobile}`}>{c.mobile}</a> : '—'}</Info>
            <Info label="Village">{c.village}</Info>
            <Info label="Problem" plain>{CATEGORY[c.category]}</Info>
            <Info label="Priority" plain><span className="capitalize">{c.priority}</span></Info>
            <Info label="Site">{c.site_name ?? '—'}</Info>
            <Info label="Location" plain>{c.latitude != null ? <a className="text-water-600 hover:underline" target="_blank" rel="noopener noreferrer"
              href={`https://www.openstreetmap.org/?mlat=${c.latitude}&mlon=${c.longitude}#map=17/${c.latitude}/${c.longitude}`}>Open on map</a> : 'Not given'}</Info>
            <Info label="Incident" plain>{c.incident_ref ? <Link className="text-water-600 hover:underline" to={`/incidents/${c.incident_ref}`}>{c.incident_ref}</Link> : 'None'}</Info>
            <Info label="Owner" plain>{c.assigned_to ? nameOf(c.assigned_to) : 'Unassigned'}</Info>
          </dl>
          <p className="text-[11px] text-slate-400">Name and number are confidential. Opening this page is recorded.</p>
          <p className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-slate-700" data-notranslate>{c.description}</p>
          {c.photos.length > 0 && <div className="flex flex-wrap gap-2">{c.photos.map((p) => <Photo key={p.id} id={p.id} />)}</div>}
          {c.resolution_note && <Notice kind="info">Message to the citizen: <span data-notranslate>{c.resolution_note}</span></Notice>}

          {!closed && (
            <div className="grid gap-4 lg:grid-cols-2">
              {lead && <Assign c={c} onDone={done} />}
              {(mine || lead) && c.status === 'assigned' && <Action title="Start work" button="Start work" optional label="Message to the citizen (optional)"
                run={(t) => complaints.progress(c.ref, t || undefined)} onDone={done} />}
              {(mine || lead) && <Action title="Resolve" button="Mark resolved" min={10} label="What was done? The citizen will see this" run={(t) => complaints.resolve(c.ref, t)} onDone={done} />}
              {lead && <Action title="Not accepted" button="Close without fixing" min={10} label="Reason (the citizen will see this)" run={(t) => complaints.reject(c.ref, t)} onDone={done} />}
            </div>
          )}
          {(mine || lead) && <Note c={c} onDone={done} />}
          {can('incident.create') && lead && !c.incident_ref && !closed && <IncidentButton c={c} onDone={done} />}

          <div>
            <h3 className="mb-2 text-sm font-semibold text-ink">History</h3>
            <ul className="space-y-2">
              {c.events.map((e, i) => (
                <li key={i} className="flex flex-wrap items-baseline gap-x-2 text-[12px] text-slate-600">
                  <span className="text-slate-400">{when(e.at)}</span>
                  <span className="font-semibold text-ink">{EVENT[e.action] ?? e.action}</span>
                  <span className="text-slate-400">{e.actor === 'citizen' ? 'citizen' : e.actor === 'scheduler' ? 'system' : nameOf(e.actor)}</span>
                  {e.public && <span className="rounded bg-emerald-50 px-1.5 text-[10px] text-emerald-700">shown to citizen</span>}
                  {e.note && <span className="basis-full pl-0 text-slate-600" data-notranslate>{e.note}</span>}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </Card>
  )
}

function Info({ label, children, plain }: { label: string; children: ReactNode; plain?: boolean }) {
  return <div><dt className="text-[11px] uppercase tracking-wide text-slate-400">{label}</dt><dd className="font-medium text-ink" {...(plain ? {} : { 'data-notranslate': true })}>{children}</dd></div>
}

/** One text box and one button that calls the API and reports its error. */
function Action({ title, button, label, run, onDone, min = 0, optional }: {
  title: string; button: string; label: string; min?: number; optional?: boolean
  run: (text: string) => Promise<unknown>; onDone: () => void
}) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function go(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try { await run(text.trim()); setText(''); onDone() } catch (x) { setErr((x as Error).message) }
    setBusy(false)
  }
  return (
    <form onSubmit={go} className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs text-slate-500">
      <h3 className="mb-1 text-sm font-semibold text-ink">{title}</h3>
      <label>{label}<textarea required={!optional} minLength={optional ? 0 : min} maxLength={1000} rows={2} value={text} onChange={(e) => setText(e.target.value)} className={field} /></label>
      {err && <div className="mt-2"><Notice kind="error">{err}</Notice></div>}
      <div className="mt-2 text-right"><button disabled={busy} className={primary}>{button}</button></div>
    </form>
  )
}

function Assign({ c, onDone }: { c: ComplaintDetail; onDone: () => void }) {
  const { people } = usePeople()
  const sites = useLoad(api.sites)
  const [who, setWho] = useState(c.assigned_to ?? '')
  const [priority, setPriority] = useState<SlaLevel>(c.priority)
  const [site, setSite] = useState(c.site_code ?? '')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function go(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try { await complaints.triage(c.ref, { assigned_to: who, priority, site_code: site || undefined, note: note || undefined }); onDone() } catch (x) { setErr((x as Error).message) }
    setBusy(false)
  }
  return (
    <form onSubmit={go} className="grid gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs text-slate-500">
      <h3 className="text-sm font-semibold text-ink">{c.assigned_to ? 'Reassign' : 'Assign'}</h3>
      <label>Assign to
        <select required value={who} onChange={(e) => setWho(e.target.value)} className={field}>
          <option value="">Choose a person…</option>
          {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name} ({p.role})</option>)}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-2">
        <label>Priority (sets the SLA)
          <select value={priority} onChange={(e) => setPriority(e.target.value as SlaLevel)} className={field}>
            {['low', 'medium', 'high', 'critical'].map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label>Site (optional)
          <select value={site} onChange={(e) => setSite(e.target.value)} className={field}>
            <option value="">Not set</option>
            {(sites.data ?? []).map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
          </select>
        </label>
      </div>
      <label>Internal note (optional)<input maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} className={field} /></label>
      {err && <Notice kind="error">{err}</Notice>}
      <div className="text-right"><button disabled={busy || !who} className={primary}>{c.assigned_to ? 'Reassign' : 'Assign'}</button></div>
    </form>
  )
}

function Note({ c, onDone }: { c: ComplaintDetail; onDone: () => void }) {
  const [text, setText] = useState('')
  const [shared, setShared] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function go(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try { await complaints.note(c.ref, text.trim(), shared); setText(''); setShared(false); onDone() } catch (x) { setErr((x as Error).message) }
    setBusy(false)
  }
  return (
    <form onSubmit={go} className="flex flex-wrap items-end gap-2 text-xs text-slate-500">
      <label className="min-w-[240px] flex-1">Add a note
        <input required minLength={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} className={field} />
      </label>
      <label className="flex items-center gap-1.5 pb-2"><input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} className="accent-water-600" />Show to the citizen</label>
      <button disabled={busy} className={secondary}>Add note</button>
      {err && <div className="basis-full"><Notice kind="error">{err}</Notice></div>}
    </form>
  )
}

function IncidentButton({ c, onDone }: { c: ComplaintDetail; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function go() {
    setBusy(true)
    setErr(null)
    try { await complaints.openIncident(c.ref); onDone() } catch (x) { setErr((x as Error).message) }
    setBusy(false)
  }
  return (
    <div className="text-xs text-slate-500">
      <button type="button" disabled={busy} onClick={go} className={secondary}>Open an incident for this complaint</button>
      <span className="ml-2">The incident does not include the citizen's name or number.</span>
      {err && <div className="mt-2"><Notice kind="error">{err}</Notice></div>}
    </div>
  )
}
