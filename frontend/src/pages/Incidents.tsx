import { Contractors } from '../components/Contractors'
import { SopLibrary } from '../components/SopLibrary'
import { AnnualPlan } from '../components/AnnualPlan'
import { ClipboardList, Plus, X } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, incidents, qa, sla, type Incident, type IncidentSeverity, type SlaItem } from '../api'
import { ago, CATEGORY_LABEL, field, SeverityPill, STATUS_LABEL, STATUS_ORDER, StatusPill } from '../components/incidentUi'
import { Maintenance } from '../components/Maintenance'
import { Complaints } from '../components/Complaints'
import { Notifications } from '../components/Notifications'
import { SlaBadge, SlaDashboard } from '../components/Sla'
import { Kpi, Loading, Notice, PageHeader } from '../components/ui'
import { useAuth, useMe, usePeople } from '../auth'
import { useLoad } from '../hooks'

const TABS = [['active', 'Active'], ...STATUS_ORDER.map((s) => [s, STATUS_LABEL[s]]), ['', 'All']] as const
const SEV_FROM_QUALITY: Record<string, IncidentSeverity> = { critical: 'high', warning: 'medium', info: 'low' }

export function Incidents() {
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const status = params.get('status') ?? 'active'
  const mine = params.get('mine') === '1'
  const issueId = params.get('issue')
  const me = useMe()
  const { can } = useAuth()
  const [creating, setCreating] = useState(can('incident.create') && (!!issueId || params.get('new') === '1'))
  const all = useLoad(() => incidents.list({ status: '' }), `all|${creating}`, 60_000)
  const slaOpen = useLoad(() => sla.items({ kind: 'incident' }), null, 60_000)
  const slaOf = (ref: string) => slaOpen.data?.find((x) => x.ref === ref)
  const rows = (all.data ?? []).filter((i) =>
    (status === 'active' ? i.status !== 'closed' : !status || i.status === status) &&
    (!mine || (i.assigned_to ?? '').toLowerCase() === me.username.toLowerCase()))
  const count = (s: string) => (all.data ?? []).filter((i) => (s === 'active' ? i.status !== 'closed' : !s || i.status === s)).length
  const set = (k: string, v: string | null) => {
    const p = new URLSearchParams(params)
    if (v === null) p.delete(k)
    else p.set(k, v)
    setParams(p, { replace: true })
  }

  const view = (['maintenance', 'sla', 'complaints'] as const).find((v) => v === params.get('view')) ?? 'incidents'
  const views = (
    <div className="mb-5 inline-flex gap-1 rounded-xl bg-slate-50 p-1 ring-1 ring-slate-200">
      {([['incidents', 'Incidents'], ['maintenance', 'Preventive maintenance'], ['sla', 'SLA'], ['complaints', 'Complaints']] as const).filter(([k]) => !HIDDEN_TABS.includes(k)).map(([k, label]) => (
        <button key={k} type="button" aria-pressed={view === k} onClick={() => set('view', k === 'incidents' ? null : k)}
          className={`rounded-lg px-4 py-2 text-sm font-medium transition ${view === k ? 'bg-water-400 text-navy shadow-sm' : 'text-slate-500 hover:bg-white'}`}>
          {label}
        </button>
      ))}
    </div>
  )

  if (view === 'complaints') {
    return (
      <>
        <PageHeader title="Citizen complaints" subtitle="Complaints sent through the public complaint page: assign them, update the citizen and close them." />
        {views}
        <Complaints />
      </>
    )
  }

  if (view === 'sla') {
    return (
      <>
        <PageHeader title="SLA and escalation" subtitle="Deadlines for incidents, work orders and maintenance, and what happens when they are missed." />
        {views}
        <SlaDashboard />
      </>
    )
  }

  if (view === 'maintenance') {
    return (
      <>
        <PageHeader title="Preventive maintenance" subtitle="Planned work for sites and devices, and what was done on each." />
        {views}
        <div role="tablist" className="mb-4 flex gap-1 border-b border-slate-200">
          {([['', 'Schedules and history'], ['plan', 'Annual Plan'], ['sop', 'SOP Library'], ['amc', 'Contractors & AMC']] as const).map(([tab, label]) => (
            <button key={label} type="button" role="tab" aria-selected={(params.get('tab') ?? '') === tab} onClick={() => set('tab', tab || null)}
              className={`min-h-11 px-4 text-sm font-semibold ${(params.get('tab') ?? '') === tab ? 'border-b-2 border-navy text-navy' : 'text-slate-500'}`}>{label}</button>
          ))}
        </div>
        {params.get('tab') === 'amc' ? <Contractors /> : params.get('tab') === 'plan' ? <AnnualPlan /> : params.get('tab') === 'sop' ? <SopLibrary /> : <Maintenance />}
      </>
    )
  }

  return (
    <>
      <PageHeader title="Incidents" subtitle="Raise → assign → fix → add evidence → approval by a second person → closed, with every step in the audit trail.">
        {can('incident.create') && <button type="button" onClick={() => setCreating(true)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy shadow-sm transition hover:bg-water-500">
          <Plus size={15} /> New incident
        </button>}
      </PageHeader>
      {views}

      <div className="mb-5 empty:hidden"><Notifications /></div>

      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi label="Open" value={count('open')} tone={count('open') ? 'bad' : 'good'} hint="not yet assigned" />
        <Kpi label="In progress" value={count('assigned') + count('in_progress')} tone="warn" hint="assigned or being worked on" />
        <Kpi label="Awaiting approval" value={count('pending_approval')} hint="needs a second person" />
        <Kpi label="Closed" value={count('closed')} tone="good" hint="approved and audited" />
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" onClick={() => set('status', k === 'active' ? null : k || 'all')}
            className={`rounded-full px-3 py-1.5 text-[12px] font-medium transition ${
              (k === 'active' ? status === 'active' : status === k || (k === '' && status === 'all')) ? 'bg-navy text-white shadow' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:ring-water-400'}`}>
            {label} <span className="ml-1 opacity-60">{count(k)}</span>
          </button>
        ))}
        <label className="ml-auto flex items-center gap-2 text-[12px] text-slate-600">
          <input type="checkbox" checked={mine} onChange={(e) => set('mine', e.target.checked ? '1' : null)} className="accent-water-600" />
          Assigned to me
        </label>
      </div>

      {all.error ? <Notice kind="error">{all.error}</Notice> : all.loading && !all.data ? <Loading /> : (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-[13px]">
            <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2.5 font-semibold">Incident</th><th className="px-3 py-2.5 font-semibold">Severity</th>
                <th className="px-3 py-2.5 font-semibold">Status</th><th className="px-3 py-2.5 font-semibold">Site</th>
                <th className="px-3 py-2.5 font-semibold">Owner</th><th className="px-3 py-2.5 font-semibold">SLA</th><th className="px-3 py-2.5 text-right font-semibold">Updated</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((i, n) => <Row key={i.id} i={i} n={n} sla={slaOf(i.ref)} onOpen={() => nav(`/incidents/${i.ref}`)} />)}
            </tbody>
          </table>
          {rows.length === 0 && (
            <div className="flex flex-col items-center gap-2 py-14 text-slate-400">
              <ClipboardList size={30} />
              <span className="text-sm">No incidents here. Raise one with “New incident” or from a Data quality issue.</span>
            </div>
          )}
        </div>
      )}

      {creating && (
        <CreateDrawer issueId={issueId} onClose={() => { setCreating(false); setParams((p) => { p.delete('issue'); p.delete('new'); return p }, { replace: true }) }}
          onCreated={(inc) => nav(`/incidents/${inc.ref}`)} />
      )}
    </>
  )
}

function Row({ i, n, sla, onOpen }: { i: Incident; n: number; sla?: SlaItem; onOpen: () => void }) {
  const { nameOf } = usePeople()
  return (
    <tr onClick={onOpen} style={{ animationDelay: `${Math.min(n, 12) * 30}ms` }}
      className="animate-fade-up cursor-pointer border-t border-slate-100 transition hover:bg-water-50/60">
      <td className="px-4 py-3">
        <div className="flex items-center gap-2"><span className="font-mono text-[11px] text-slate-400">{i.ref}</span>
          <span className="text-[11px] text-slate-400">· {CATEGORY_LABEL[i.category] ?? i.category}</span>
          {i.status !== 'closed' && i.escalation_level > 1 && <span className="rounded bg-red-50 px-1.5 text-[10px] font-semibold text-red-700 ring-1 ring-inset ring-red-200">Level {i.escalation_level}</span>}</div>
        <div className="font-semibold text-ink">{i.title}</div>
      </td>
      <td className="px-3 py-3"><SeverityPill severity={i.severity} /></td>
      <td className="px-3 py-3"><StatusPill status={i.status} /></td>
      <td className="px-3 py-3 text-slate-600">{i.site_name ?? '—'}</td>
      <td className="px-3 py-3 text-slate-600">{i.assigned_to ? nameOf(i.assigned_to) : <span className="text-slate-400">unassigned</span>}</td>
      <td className="px-3 py-3">{sla ? <SlaBadge status={sla.status} /> : <span className="text-slate-300">—</span>}</td>
      <td className="px-3 py-3 text-right text-slate-500">{ago(i.updated_at)}</td>
    </tr>
  )
}

function CreateDrawer({ issueId, onClose, onCreated }: { issueId: string | null; onClose: () => void; onCreated: (i: Incident) => void }) {
  const { can } = useAuth()
  const { people } = usePeople()
  const sites = useLoad(api.sites)
  const devices = useLoad(api.devices)
  const issue = useLoad(() => (issueId ? qa.issue(issueId) : Promise.resolve(null)), issueId)
  const [f, setF] = useState({ title: '', description: '', category: 'equipment', severity: 'medium' as IncidentSeverity, site_code: '', device_code: '', assigned_to: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const up = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }))

  useEffect(() => {
    const q = issue.data
    if (!q) return
    setF((x) => ({
      ...x,
      title: `${q.rule_name}: ${q.tag_name ?? q.device_name ?? ''}${q.site_name ? ` at ${q.site_name}` : ''}`.slice(0, 200),
      description: `Raised from Data quality issue (${q.rule_code}). ${Object.entries(q.detail).filter(([k]) => k !== 'batch_id').map(([k, v]) => `${k.replace(/_/g, ' ')}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join('; ')}`,
      category: 'data_quality',
      severity: SEV_FROM_QUALITY[q.severity] ?? 'medium',
      site_code: q.site_code ?? '',
      device_code: q.device_code ?? '',
    }))
  }, [issue.data])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setErr(null)
    if (f.title.trim().length < 3) return setErr('Give the incident a short title.')
    setBusy(true)
    try {
      onCreated(await incidents.create({
        title: f.title.trim(), description: f.description.trim() || undefined, category: f.category, severity: f.severity,
        site_code: f.device_code ? undefined : f.site_code || undefined, device_code: f.device_code || undefined,
        quality_issue_id: issueId ?? undefined, assigned_to: f.assigned_to || undefined,
      }))
    } catch (e2) {
      setErr((e2 as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const siteDevices = (devices.data ?? []).filter((d) => !f.site_code || d.site_code === f.site_code)
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/30 backdrop-blur-[2px]" onClick={onClose}>
      <form onSubmit={submit} onClick={(e) => e.stopPropagation()}
        className="flex h-full w-full max-w-xl animate-fade-up flex-col overflow-y-auto bg-white shadow-2xl">
        <div className="sticky top-0 flex items-center justify-between border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-ink">New incident</h2>
            {issueId && <p className="text-[12px] text-slate-500">From a Data quality issue: site, device and severity filled in.</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100"><X size={18} /></button>
        </div>
        <div className="space-y-4 px-6 py-5">
          <label className="block text-xs text-slate-500">Title
            <input value={f.title} onChange={up('title')} maxLength={200} placeholder="e.g. Pump 2 tripping at Yadiki" className={field} />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs text-slate-500">Category
              <select value={f.category} onChange={up('category')} className={field}>
                {Object.entries(CATEGORY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            <label className="block text-xs text-slate-500">Severity
              <select value={f.severity} onChange={up('severity')} className={field}>
                {['low', 'medium', 'high', 'critical'].map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
            <label className="block text-xs text-slate-500">Site
              <select value={f.site_code} onChange={(e) => setF((x) => ({ ...x, site_code: e.target.value, device_code: '' }))} className={field}>
                <option value="">— none —</option>
                {(sites.data ?? []).map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
              </select>
            </label>
            <label className="block text-xs text-slate-500">Device
              <select value={f.device_code} onChange={up('device_code')} className={field}>
                <option value="">— none —</option>
                {siteDevices.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
              </select>
            </label>
          </div>
          <label className="block text-xs text-slate-500">What happened
            <textarea value={f.description} onChange={up('description')} rows={4} className={field} />
          </label>
          {can('incident.assign') && (
            <label className="block text-xs text-slate-500">Assign to (optional)
              <select value={f.assigned_to} onChange={up('assigned_to')} className={field}>
                <option value="">— decide later —</option>
                {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name} ({p.role})</option>)}
              </select>
            </label>
          )}
          {err && <Notice kind="error">{err}</Notice>}
          <p className="text-[11px] text-slate-400">WaterGrid does not operate pumps or valves. The incident records what people do in the field.</p>
        </div>
        <div className="sticky bottom-0 mt-auto flex justify-end gap-2 border-t border-slate-200 bg-white px-6 py-3">
          <button type="button" onClick={onClose} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium hover:bg-slate-50">Cancel</button>
          <button disabled={busy} className="rounded-lg bg-water-400 px-4 py-2 text-sm font-semibold text-navy transition hover:bg-water-500 disabled:opacity-50">
            {busy ? 'Creating…' : 'Create incident'}
          </button>
        </div>
      </form>
    </div>
  )
}

// Tabs hidden for now. To show one again, put // in front of its line.
const HIDDEN_TABS: string[] = [
  'maintenance',
  'sla',
]
