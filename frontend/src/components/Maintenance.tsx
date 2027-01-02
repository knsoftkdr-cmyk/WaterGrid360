import { SopChecklist } from './SopChecklist'
import { sopApi, type Sheet } from '../sopApi'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, maintenance, sla, type MaintenanceHistory, type MaintenanceOutcome, type MaintenanceSchedule, type SlaLevel } from '../api'
import { useAuth, useMe, usePeople } from '../auth'
import { useLoad } from '../hooks'
import { field } from './incidentUi'
import { MaintenanceIntelligence } from './MaintenanceIntelligence'
import { Notifications } from './Notifications'
import { SlaBadge } from './Sla'
import { Badge, Card, Loading, Notice } from './ui'

const STATE = { overdue: ['offline', 'Overdue'], due_soon: ['delayed', 'Due soon'], scheduled: ['ok', 'Scheduled'], paused: ['none', 'Paused'] } as const
const OUTCOME: Record<MaintenanceOutcome, string> = { completed: 'Completed', partial: 'Partly done', not_possible: 'Could not be done' }
const day = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })
const todayIST = () => new Date(Date.now() + 5.5 * 3600_000).toISOString().slice(0, 10)
const asset = (a: { site_name: string; device_name: string | null; component: string | null }) =>
  [a.site_name, a.device_name, a.component].filter(Boolean).join(', ')

const primary = 'rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy transition hover:bg-water-500 disabled:opacity-50'
const secondary = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[12px] font-medium hover:bg-slate-50'

type Open = { kind: 'new' } | { kind: 'edit' | 'done'; s: MaintenanceSchedule } | { kind: 'adhoc'; from?: MaintenanceHistory } | null

const REVIEW = { submitted: ['delayed', 'Awaiting review'], approved: ['ok', 'Approved'], returned: ['offline', 'Returned'] } as const
const FILE_ACCEPT = 'image/jpeg,image/png,image/webp,application/pdf'

/** Task 76: draft checklists. An engineer must check them against the maker's manual before use. */
const CHECKLISTS: Record<string, string> = {
  'Pump set': ['Isolate and lock off power before touching the pump', 'Check for leaks at gland or seal', 'Check bearing noise, vibration and heat', 'Check coupling and foundation bolts', 'Check cable, terminals and earthing', 'Restore power, note pressure and flow'].join('\n- '),
  'Flow meter': ['Check display and error codes', 'Check cable and power supply', 'Check for leaks at the joints', 'Compare reading with the telemetry value', 'Note the totaliser reading'].join('\n- '),
  'Level sensor': ['Clean the sensor face or probe', 'Check cable and mounting', 'Measure the level by hand and compare', 'Note both readings'].join('\n- '),
  'Chlorine analyser': ['Clean the sample line and cell', 'Check sample flow', 'Do a hand test and compare', 'Calibrate as per the maker manual', 'Note both readings'].join('\n- '),
}

/** Uploads one by one; returns a message naming any that failed. */
async function upload(ref: string, files: File[]): Promise<string | null> {
  const failed: string[] = []
  for (const file of files) {
    try {
      await maintenance.addFile(ref, file)
    } catch (e) {
      failed.push(`${file.name} (${(e as Error).message})`)
    }
  }
  return failed.length ? `${ref} was submitted, but these files were not attached: ${failed.join(', ')}. Add them from "Awaiting review".` : null
}

/** Schedules and history for one device (on its page) or for every asset (under Incidents). */
export function Maintenance({ deviceCode }: { deviceCode?: string }) {
  const { can } = useAuth()
  const me = useMe()
  const { nameOf } = usePeople()
  const [version, setVersion] = useState(0)
  const [open, setOpen] = useState<Open>(null)
  const [error, setError] = useState<string | null>(null)
  const key = `${deviceCode ?? 'all'}|${version}`
  const schedules = useLoad(() => maintenance.schedules({ device: deviceCode }), key, 60_000)
  const history = useLoad(() => maintenance.history({ device: deviceCode }), key, 60_000)
  const waiting = useLoad(() => maintenance.history({ device: deviceCode, review: 'submitted' }), key, 60_000)
  const slaItems = useLoad(() => sla.items({ kind: 'maintenance' }), key, 60_000)
  const done = (warning?: string | null) => { setOpen(null); setError(warning ?? null); setVersion((v) => v + 1) }
  const returned = (s: MaintenanceSchedule) => !s.pending_ref &&
    history.data?.find((h) => h.schedule_ref === s.ref && h.due_on === s.next_due && h.review_status === 'returned')
  async function act(fn: () => Promise<unknown>) {
    setError(null)
    try {
      await fn()
      done()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const rows = schedules.data ?? []
  const overdue = rows.filter((s) => s.state === 'overdue').length
  const soon = rows.filter((s) => s.state === 'due_soon').length
  const mayRecord = (s: MaintenanceSchedule) =>
    s.active && can('incident.work') && (!s.assigned_to || can('incident.assign') || s.assigned_to.toLowerCase() === me.username.toLowerCase())

  return (
    <div className="space-y-5">
      {!deviceCode && <Notifications />}
      {!deviceCode && <MaintenanceIntelligence refreshKey={version} />}
      <Card title="Maintenance schedules" action={
        <div className="flex flex-wrap justify-end gap-2">
          {can('incident.assign') && <button type="button" className={primary} onClick={() => setOpen({ kind: 'new' })}>New schedule</button>}
        </div>}>
        {open && open.kind !== 'adhoc' && <MaintenanceForm key={open.kind + ('s' in open ? open.s.id : '')} open={open} deviceCode={deviceCode} onClose={() => setOpen(null)} onSaved={done} />}
        {error && <div className="mb-3"><Notice kind="error">{error}</Notice></div>}
        {schedules.error ? <Notice kind="error">{schedules.error}</Notice> : !schedules.data ? <Loading /> : rows.length === 0 ? (
          <p className="text-sm text-slate-500">No maintenance is scheduled{deviceCode ? ' for this device' : ''}.</p>
        ) : (
          <>
            <p className="mb-2 text-xs text-slate-500">{overdue} overdue, {soon} due within 7 days</p>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-[13px]">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-2 pr-3">Task</th><th className="px-3">Due</th><th className="px-3">Every</th><th className="px-3">Owner</th><th /></tr>
                </thead>
                <tbody>
                  {rows.map((s) => (
                    <tr key={s.id} className="border-t border-slate-100 align-top">
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold text-ink" data-notranslate>{s.title}</div>
                        <div className="text-[11px] text-slate-500" data-notranslate>{s.ref} · {asset(s)} · {s.priority} priority</div>
                        {s.work_order_ref && <div className="text-[11px] text-slate-500">Work order <span data-notranslate>{s.work_order_ref}</span></div>}
                        {s.pending_ref && <Badge status="delayed" label="Awaiting review" />}
                        {returned(s) && <div className="text-[12px] text-amber-700">Returned for correction: <span data-notranslate>{(returned(s) as MaintenanceHistory).review_note}</span></div>}
                        {s.instructions && <div className="mt-1 max-w-md whitespace-pre-wrap text-[12px] text-slate-500" data-notranslate>{s.instructions}</div>}
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">{day(s.next_due)}<div><Badge status={STATE[s.state][0]} label={STATE[s.state][1]} />
                        {slaItems.data?.find((x) => x.ref === s.ref) && <span className="ml-1"><SlaBadge status={slaItems.data.find((x) => x.ref === s.ref)!.status} /></span>}</div></td>
                      <td className="px-3 py-2.5 whitespace-nowrap">{s.interval_days} days</td>
                      <td className="px-3 py-2.5">{s.assigned_to ? nameOf(s.assigned_to) : <span className="text-slate-400">unassigned</span>}</td>
                      <td className="py-2.5 text-right whitespace-nowrap">
                        <div className="flex justify-end gap-1.5">
                          <Link className={secondary} to={`/spares?tab=requests&schedule=${s.id}`}>Request part</Link>
                          {mayRecord(s) && !s.pending_ref && <button type="button" className={secondary} onClick={() => setOpen({ kind: 'done', s })}>Record work</button>}
                          {can('incident.assign') && <>
                            <button type="button" className={secondary} onClick={() => setOpen({ kind: 'edit', s })}>Edit</button>
                            <button type="button" className={secondary} onClick={() => act(() => maintenance.update(s.id, { active: !s.active }))}>{s.active ? 'Pause' : 'Resume'}</button>
                          </>}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>

      {!!waiting.data?.length && (
        <Card title="Awaiting review">
          <ul className="divide-y divide-slate-100">
            {waiting.data.map((h) => (
              <ReviewRow key={h.ref} h={h} who={nameOf(h.performed_by)} mine={h.performed_by === me.username}
                canReview={can('incident.approve')} canAttach={can('incident.work') && (h.performed_by === me.username || can('incident.assign'))} onDone={done} />
            ))}
          </ul>
        </Card>
      )}

      <Card title="Service history" action={can('incident.work') &&
        <button type="button" className={secondary} onClick={() => setOpen({ kind: 'adhoc' })}>Record service</button>}>
        {open?.kind === 'adhoc' && <MaintenanceForm key={open.from?.ref ?? 'adhoc'} open={open} deviceCode={deviceCode} onClose={() => setOpen(null)} onSaved={done} />}
        {history.error ? <Notice kind="error">{history.error}</Notice> : !history.data ? <Loading /> : history.data.every((h) => h.review_status === 'submitted') ? (
          <p className="text-sm text-slate-500">Insufficient service history. No approved or returned work has been recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-[13px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-2 pr-3">Device and date</th><th className="px-3">Work performed</th><th className="px-3">Technician</th><th className="px-3">Status</th><th className="px-3">Remarks</th></tr>
              </thead>
              <tbody>
                {history.data.filter((h) => h.review_status !== 'submitted').map((h) => (
                  <ServiceRow key={h.ref} h={h} who={nameOf(h.performed_by)}
                    onRedo={h.review_status === 'returned' && !h.schedule_ref && h.performed_by === me.username ? () => setOpen({ kind: 'adhoc', from: h }) : undefined} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {history.data?.length === 200 && <p className="mt-2 text-xs text-slate-400">Showing the latest 200 records.</p>}
      </Card>
    </div>
  )
}

function ServiceRow({ h, who, onRedo }: { h: MaintenanceHistory; who: string; onRedo?: () => void }) {
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="py-2.5 pr-3">
        <div className="font-semibold text-ink" data-notranslate>{h.device_name ?? h.site_name}</div>
        <div className="text-[11px] text-slate-500">{day(h.performed_on)}</div>
        <div className="text-[11px] text-slate-500" data-notranslate>{[h.device_name && h.site_name, h.component].filter(Boolean).join(', ')}</div>
      </td>
      <td className="px-3 py-2.5">
        <div data-notranslate>{h.title}</div>
        <div className="text-[11px] text-slate-500">
          <span data-notranslate>{h.ref}</span>
          {h.incident_ref ? <> · <Link className="text-water-600 hover:underline" to={`/incidents/${h.incident_ref}`}>{h.incident_ref}</Link></>
            : <> · {h.schedule_ref ?? 'Unplanned'}{h.due_on ? `, was due ${day(h.due_on)}` : ''}</>}
        </div>
      </td>
      <td className="px-3 py-2.5">{who}</td>
      <td className="px-3 py-2.5">
        <div>{OUTCOME[h.outcome]}</div>
        {h.source === 'maintenance' && <Badge status={REVIEW[h.review_status][0]} label={REVIEW[h.review_status][1]} />}
      </td>
      <td className="max-w-xs px-3 py-2.5 text-slate-600">
        <div data-notranslate>{h.notes}</div>
        {h.review_note && <div className="text-[12px] text-slate-500">Review: <span data-notranslate>{h.review_note}</span></div>}
        <Files h={h} />
        {onRedo && <button type="button" className={`${secondary} mt-1`} onClick={onRedo}>Correct and resubmit</button>}
      </td>
    </tr>
  )
}

function Files({ h }: { h: MaintenanceHistory }) {
  const [err, setErr] = useState<string | null>(null)
  if (!h.files.length) return null
  return (
    <div className="mt-1 flex flex-wrap gap-2">
      {h.files.map((f) => (
        <button key={f.id} type="button" className="text-[12px] text-water-600 hover:underline" data-notranslate
          onClick={() => maintenance.openFile(f.id, f.filename).catch((e: Error) => setErr(e.message))}>{f.filename}</button>
      ))}
      {err && <span className="text-[12px] text-red-600">{err}</span>}
    </div>
  )
}

function ReviewRow({ h, who, mine, canReview, canAttach, onDone }: {
  h: MaintenanceHistory; who: string; mine: boolean; canReview: boolean; canAttach: boolean; onDone: (warning?: string | null) => void
}) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  async function run(fn: () => Promise<string | null | void>) {
    setBusy(true)
    setErr(null)
    try {
      onDone((await fn()) || null)
    } catch (e) {
      setErr((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <HistoryRow h={h} who={who}>
      {canAttach && (
        <label className="mt-2 block text-[12px] text-slate-500">Add photos or PDFs
          <input type="file" multiple accept={FILE_ACCEPT} disabled={busy} className="ml-2 text-[12px]"
            onChange={(e) => run(() => upload(h.ref, [...(e.target.files ?? [])]))} />
        </label>
      )}
      {canReview && (mine ? <p className="mt-1 text-[12px] text-slate-400">A second engineer must review your own work.</p> : (
        <div className="mt-2 flex flex-wrap gap-2">
          <input aria-label="Review note" placeholder="Review note (required to return)" maxLength={1000} value={note}
            onChange={(e) => setNote(e.target.value)} className={`${field} !mt-0 min-w-0 flex-1`} />
          <button type="button" disabled={busy} className={primary} onClick={() => run(async () => { await maintenance.review(h.ref, true, note || undefined) })}>Approve</button>
          <button type="button" disabled={busy || note.trim().length < 5} className={secondary} onClick={() => run(async () => { await maintenance.review(h.ref, false, note) })}>Return</button>
        </div>
      ))}
      {err && <div className="mt-2"><Notice kind="error">{err}</Notice></div>}
    </HistoryRow>
  )
}

function HistoryRow({ h, who, children }: { h: MaintenanceHistory; who: string; children?: ReactNode }) {
  return (
    <li className="py-2.5 text-[13px]">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-semibold text-ink" data-notranslate>{h.title}</span>
        <span className="text-slate-500">{day(h.performed_on)}, {who}</span>
      </div>
      <div className="text-[11px] text-slate-500">
        <span data-notranslate>{h.ref} · {asset(h)}</span>
        {h.incident_ref ? <> · <Link className="text-water-600 hover:underline" to={`/incidents/${h.incident_ref}`}>{h.incident_ref}</Link></>
          : <> · {h.schedule_ref ?? 'Unplanned'} · {OUTCOME[h.outcome]}{h.due_on ? `, was due ${day(h.due_on)}` : ''}</>}
      </div>
      <div className="mt-1 text-slate-600" data-notranslate>{h.notes}</div>
      {h.source === 'maintenance' && <Badge status={REVIEW[h.review_status][0]} label={REVIEW[h.review_status][1]} />}
      {h.review_note && <span className="ml-2 text-[12px] text-slate-500" data-notranslate>{h.review_note}</span>}
      <Files h={h} />
      {children}
    </li>
  )
}

function MaintenanceForm({ open, deviceCode, onClose, onSaved }: { open: NonNullable<Open>; deviceCode?: string; onClose: () => void; onSaved: (warning?: string | null) => void }) {
  const from = open.kind === 'adhoc' ? open.from : undefined
  const { can } = useAuth()
  const { people } = usePeople()
  const me = useMe()
  const s = 's' in open ? open.s : null
  const planning = open.kind === 'new' || open.kind === 'edit'
  const pickAsset = !deviceCode && (open.kind === 'new' || open.kind === 'adhoc')
  const sites = useLoad(api.sites)
  const devices = useLoad(api.devices)
  const [f, setF] = useState({
    site_code: from?.site_code ?? '', device_code: deviceCode ?? from?.device_code ?? '', component: s?.component ?? from?.component ?? '', title: s?.title ?? from?.title ?? '', instructions: s?.instructions ?? '',
    interval_days: String(s?.interval_days ?? 30), priority: (s?.priority ?? 'medium') as SlaLevel, next_due: s?.next_due ?? todayIST(), assigned_to: s?.assigned_to ?? '',
    performed_on: todayIST(), outcome: 'completed' as MaintenanceOutcome, notes: from?.notes ?? '',
  })
  const [files, setFiles] = useState<File[]>([])
  const [sheets, setSheets] = useState<Sheet[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const up = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }))

  async function submit(e: FormEvent) {
    e.preventDefault()
    setErr(null)
    setBusy(true)
    const where = { site_code: f.site_code || undefined, device_code: f.device_code || undefined }
    const plan = {
      priority: f.priority, title: f.title, component: f.component || null, instructions: f.instructions || null,
      interval_days: Number(f.interval_days), next_due: f.next_due, assigned_to: f.assigned_to || null,
    }
    const work = { performed_on: f.performed_on, outcome: f.outcome, notes: f.notes }
    try {
      let ref: string | null = null
      if (open.kind === 'new') await maintenance.create({ ...plan, ...where })
      else if (open.kind === 'edit') await maintenance.update(open.s.id, plan)
      else if (open.kind === 'done' && sheets.length) ref = (await sopApi.completeWork(open.s.id, { ...work, due_on: open.s.next_due, checklists: sheets })).record_ref
      else if (open.kind === 'done') ref = (await maintenance.complete(open.s.id, { ...work, due_on: open.s.next_due })).record_ref
      else ref = (await maintenance.record({ ...work, ...where, title: f.title, component: f.component || undefined })).ref
      onSaved(ref ? await upload(ref, files) : null)
    } catch (e2) {
      setErr((e2 as Error).message)
      setBusy(false)
    }
  }

  const heading = { new: 'New schedule', edit: 'Edit schedule', done: 'Record work', adhoc: 'Record service' }[open.kind]
  return (
    <form onSubmit={submit} className="mb-5 grid gap-3 rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-xs text-slate-500 sm:grid-cols-2">
      <h3 className="text-sm font-semibold text-ink sm:col-span-2">{heading}{open.kind === 'done' && `: ${open.s.title}`}</h3>
      {pickAsset && <>
        <label>Site
          <select required={!f.device_code} value={f.site_code} onChange={(e) => setF((x) => ({ ...x, site_code: e.target.value, device_code: '' }))} className={field}>
            <option value="">Choose a site</option>
            {(sites.data ?? []).map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}
          </select>
        </label>
        <label>Device (optional)
          <select value={f.device_code} onChange={up('device_code')} className={field}>
            <option value="">Whole site</option>
            {(devices.data ?? []).filter((d) => !f.site_code || d.site_code === f.site_code).map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
          </select>
        </label>
      </>}
      {open.kind !== 'done' && <>
        <label>Task
          <input required minLength={3} maxLength={200} value={f.title} onChange={up('title')} className={field} />
        </label>
        <label>Part (optional)
          <input maxLength={80} value={f.component} onChange={up('component')} placeholder="e.g. Pump 2" className={field} />
        </label>
      </>}
      {planning ? <>
        <label>Repeat every (days)
          <input required type="number" min={1} max={3650} value={f.interval_days} onChange={up('interval_days')} className={field} />
        </label>
        <label>Priority (sets the SLA)
          <select value={f.priority} onChange={up('priority')} className={field}>
            {['low', 'medium', 'high', 'critical'].map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label>Next due
          <input required type="date" value={f.next_due} onChange={up('next_due')} className={field} />
        </label>
        {can('incident.assign') && <label>Owner (optional)
          <select value={f.assigned_to} onChange={up('assigned_to')} className={field}>
            <option value="">Unassigned</option>
            {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name} ({p.role})</option>)}
          </select>
        </label>}
        {can('incident.assign') && f.instructions.includes('(DRAFT, engineer to check)') && (
          <div className="sm:col-span-2">
            <button type="button" className={secondary} onClick={() => setF((x) => ({ ...x, instructions: x.instructions.split('(DRAFT, engineer to check)').join(`(Approved by ${me.full_name}, ${todayIST()})`).slice(0, 2000) }))}>Approve checklist</button>
            <span className="ml-2">Check every step first, then press Save.</span>
          </div>
        )}
        <label className="sm:col-span-2">Add a draft checklist (optional)
          <select value="" className={field} onChange={(e) => {
            const name = e.target.value
            if (name) setF((x) => ({ ...x, instructions: [x.instructions, `${name} checklist (DRAFT, engineer to check):\n- ${CHECKLISTS[name]}`].filter(Boolean).join('\n\n').slice(0, 2000) }))
          }}>
            <option value="">Choose asset type</option>
            {Object.keys(CHECKLISTS).map((k) => <option key={k}>{k}</option>)}
          </select>
        </label>
        <label className="sm:col-span-2">Instructions (optional)
          <textarea rows={3} maxLength={2000} value={f.instructions} onChange={up('instructions')} className={field} />
        </label>
      </> : <>
        <label>Date of work
          <input required type="date" max={todayIST()} value={f.performed_on} onChange={up('performed_on')} className={field} />
        </label>
        <label>Result
          <select value={f.outcome} onChange={up('outcome')} className={field}>
            {Object.entries(OUTCOME).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        {open.kind === 'done' && <div className="sm:col-span-2"><SopChecklist scheduleId={open.s.id} onChange={setSheets} /></div>}
        <label className="sm:col-span-2">What was done or found
          <textarea required minLength={10} maxLength={2000} rows={3} value={f.notes} onChange={up('notes')} className={field} />
        </label>
        <label className="sm:col-span-2">Photos or PDFs (optional, up to 10, 8 MB each)
          <input type="file" multiple accept={FILE_ACCEPT} onChange={(e) => setFiles([...(e.target.files ?? [])])} className="mt-1 block text-[12px]" />
        </label>
      </>}
      {err && <div className="sm:col-span-2"><Notice kind="error">{err}</Notice></div>}
      <div className="flex justify-end gap-2 sm:col-span-2">
        <button type="button" onClick={onClose} className={secondary}>Cancel</button>
        <button disabled={busy} className={primary}>{busy ? 'Saving…' : planning ? 'Save' : 'Submit for review'}</button>
      </div>
    </form>
  )
}
