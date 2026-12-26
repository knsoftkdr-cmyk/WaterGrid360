import { useState } from 'react'
import { Link } from 'react-router-dom'
import { sla, type SlaItem, type SlaKind, type SlaLevel, type SlaPolicy, type SlaStatus } from '../api'
import { useAuth, useMe, usePeople } from '../auth'
import { useLoad } from '../hooks'
import { EscalationSettings } from './Escalation'
import { field } from './incidentUi'
import { Notifications } from './Notifications'
import { Badge, Card, Kpi, Loading, Notice } from './ui'

const STATUS_LABEL: Record<SlaStatus | 'met', string> = { on_track: 'On track', due_soon: 'Due soon', overdue: 'Overdue', breached: 'Breached', met: 'Met' }
const KIND_LABEL: Record<SlaKind, string> = { incident: 'Incidents', work_order: 'Work orders', maintenance: 'Maintenance', complaint: 'Complaints' }
const KIND_ONE: Record<SlaKind, string> = { incident: 'Incident', work_order: 'Work order', maintenance: 'Maintenance', complaint: 'Complaint' }
const LEVELS: SlaLevel[] = ['critical', 'high', 'medium', 'low']
const primary = 'rounded-lg bg-water-400 px-3 py-1.5 text-[12px] font-semibold text-navy transition hover:bg-water-500 disabled:opacity-50'

export function SlaBadge({ status }: { status: SlaStatus | 'met' }) {
  return <Badge status={status} label={STATUS_LABEL[status]} />
}

const when = (iso: string) => new Date(iso).toLocaleString('en-IN', {
  day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata',
})
/** 90 → "1 h 30 min", 1440 → "1 day". */
function span(min: number): string {
  if (min < 60) return `${min} min`
  if (min < 1440) return `${+(min / 60).toFixed(1)} h`
  const d = +(min / 1440).toFixed(1)
  return d === 1 ? '1 day' : `${d} days`
}

/** Compliance, open tasks and escalation history; administrators can also edit the deadlines. */
export function SlaDashboard() {
  const { can } = useAuth()
  const me = useMe()
  const { nameOf } = usePeople()
  const [days, setDays] = useState(30)
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [mine, setMine] = useState(false)
  const summary = useLoad(() => sla.summary(days), days, 60_000)
  const items = useLoad(() => sla.items(), null, 60_000)
  const history = useLoad(sla.escalations, null, 60_000)
  const [allHistory, setAllHistory] = useState(false)
  const rows = (items.data ?? []).filter((i) => (!kind || i.kind === kind) && (!status || i.status === status) &&
    (!mine || (i.assigned_to ?? '').toLowerCase() === me.username.toLowerCase()))
  const c = summary.data?.counts
  const pct = summary.data?.compliance_pct

  return (
    <div className="space-y-5">
      <Notifications />
      {summary.error ? <Notice kind="error">{summary.error}</Notice> : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Kpi label="Open tasks" value={c ? c.on_track + c.due_soon + c.overdue + c.breached : '…'} />
          <Kpi label="Due soon" value={c?.due_soon ?? '…'} tone={c?.due_soon ? 'warn' : 'default'} />
          <Kpi label="Overdue" value={c?.overdue ?? '…'} tone={c?.overdue ? 'warn' : 'default'} />
          <Kpi label="Breached" value={c?.breached ?? '…'} tone={c?.breached ? 'bad' : 'default'} />
          <Kpi label="Deadline compliance" value={pct == null ? '—' : `${pct}%`} hint={`last ${days} days`}
            tone={pct == null ? 'default' : pct >= 90 ? 'good' : pct >= 70 ? 'warn' : 'bad'} />
        </div>
      )}

      <Card title="Deadline compliance" action={
        <select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))} className={`${field} !mt-0 !w-auto`}>
          {[7, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>}>
        {!summary.data ? <Loading /> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] text-[13px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-2">Type</th><th>Met in time</th><th>Finished late</th><th>Open and late</th><th>Compliance</th></tr>
              </thead>
              <tbody>
                {(Object.keys(KIND_LABEL) as SlaKind[]).map((k) => {
                  const r = summary.data!.by_kind[k]
                  return (
                    <tr key={k} className="border-t border-slate-100">
                      <td className="py-2 font-semibold">{KIND_LABEL[k]}</td><td>{r.met}</td><td>{r.late}</td><td>{r.open_late}</td>
                      <td>{r.compliance_pct == null ? <span className="text-slate-400">no tasks yet</span> : `${r.compliance_pct}%`}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-3 text-[11px] text-slate-500">
          On track: nothing needs attention. Due soon: inside the warning period. Overdue: deadline passed, short grace before escalation.
          Breached: past the grace and escalated, or finished late. Maintenance starts at midnight on its due date; a work order with its own due date uses that.
        </p>
      </Card>

      <Card title="Open tasks" action={
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-600">
          <select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)} className={`${field} !mt-0 !w-auto`}>
            <option value="">All types</option>
            {(Object.keys(KIND_LABEL) as SlaKind[]).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
          <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} className={`${field} !mt-0 !w-auto`}>
            <option value="">Any status</option>
            {(['breached', 'overdue', 'due_soon', 'on_track'] as const).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} className="accent-water-600" />Assigned to me</label>
        </div>}>
        {items.error ? <Notice kind="error">{items.error}</Notice> : !items.data ? <Loading /> : rows.length === 0 ? (
          <p className="text-sm text-slate-500">No open tasks match.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-[13px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-2 pr-3">Task</th><th>Priority</th><th>Owner</th><th>Deadline</th><th>Status</th><th>Escalated</th></tr>
              </thead>
              <tbody>
                {rows.map((i) => <ItemRow key={`${i.kind}-${i.item_id}`} i={i} owner={i.assigned_to ? nameOf(i.assigned_to) : null} />)}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Escalation history">
        {history.error ? <Notice kind="error">{history.error}</Notice> : !history.data ? <Loading /> : history.data.length === 0 ? (
          <p className="text-sm text-slate-500">Nothing has been escalated.</p>
        ) : (
          <>
          <ul className="divide-y divide-slate-100 text-[13px]">
            {(allHistory ? history.data : history.data.slice(0, 5)).map((e) => (
              <li key={e.id} className="py-2.5">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-semibold text-ink" data-notranslate>{e.item_ref} · {e.title}</span>
                  <span className="text-slate-500">{when(e.created_at)}</span>
                </div>
                <div className="text-[12px] text-slate-500">
                  {KIND_ONE[e.item_kind]} · level {e.level} ({e.level_name ?? (e.level === 1 ? 'engineer' : 'administrator')}) ·{' '}
                  {e.reason === 'manual' ? `escalated by ${nameOf(e.escalated_by)}` : `missed ${e.reason} deadline`}
                  {e.owner ? ` · owner then: ${nameOf(e.owner)}` : ''}
                  {e.site_name ? <> · <span data-notranslate>{e.site_name}</span></> : null}
                </div>
                <div className="text-[12px] text-slate-500">Told: {e.notified.length ? e.notified.map(nameOf).join(', ') : 'nobody was available'}</div>
              </li>
            ))}
          </ul>
          {history.data.length > 5 && (
            <button type="button" aria-expanded={allHistory} onClick={() => setAllHistory(!allHistory)}
              className="mt-2 w-full rounded-lg border border-slate-200 py-2 text-[12.5px] font-semibold text-water-700 hover:bg-slate-50">
              {allHistory ? 'Show less' : `Show more (${history.data.length - 5})`}
            </button>
          )}
          </>
        )}
      </Card>

      {can('sla.manage') && <><EscalationSettings /><PolicyEditor /></>}
    </div>
  )
}

function ItemRow({ i, owner }: { i: SlaItem; owner: string | null }) {
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="py-2.5 pr-3">
        <div className="font-semibold text-ink" data-notranslate>
          {i.kind === 'incident' ? <Link className="hover:underline" to={`/incidents/${i.ref}`}>{i.title}</Link> : i.title}
        </div>
        <div className="text-[11px] text-slate-500" data-notranslate>{i.ref} · {KIND_ONE[i.kind]}{i.site_name ? ` · ${i.site_name}` : ''}</div>
      </td>
      <td className="capitalize">{i.level}</td>
      <td>{owner ?? <span className="text-slate-400">unassigned</span>}</td>
      <td className="whitespace-nowrap">{when(i.deadline_at)}<div className="text-[11px] text-slate-500">{i.deadline_kind}</div></td>
      <td><SlaBadge status={i.status} /></td>
      <td>{i.escalation_level ? `Level ${i.escalation_level}` : <span className="text-slate-300">—</span>}</td>
    </tr>
  )
}

const FIELDS = [
  ['response_minutes', 'Respond within'], ['resolution_minutes', 'Resolve within'], ['warn_minutes', 'Warn before deadline'],
  ['escalate_after_minutes', 'First escalation after'], ['escalate_admin_after_minutes', 'Then next after'],
] as const

function PolicyEditor() {
  const [version, setVersion] = useState(0)
  const policies = useLoad(sla.policies, version)
  return (
    <Card title="SLA settings (administrators)">
      <p className="mb-3 text-[12px] text-slate-500">
        All times are in minutes. Work orders follow their incident's severity; maintenance and complaints follow their own priority.
        Changes apply to open tasks straight away. For incidents, "Respond within" is the time to acknowledge, and escalations
        follow the hierarchy above; other work escalates to an engineer, then an administrator.
      </p>
      {policies.error ? <Notice kind="error">{policies.error}</Notice> : !policies.data ? <Loading /> : (
        <div className="space-y-5">
          {(['incident', 'work_order', 'maintenance', 'complaint'] as SlaKind[]).map((k) => (
            <div key={k} className="overflow-x-auto">
              <h3 className="mb-1 text-sm font-semibold text-ink">{KIND_LABEL[k]}</h3>
              <table className="w-full min-w-[820px] text-[12px]">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-1">{k === 'maintenance' || k === 'complaint' ? 'Priority' : 'Severity'}</th>{FIELDS.map(([f, l]) => <th key={f}>{l}</th>)}<th /></tr>
                </thead>
                <tbody>
                  {LEVELS.map((lv) => policies.data!.filter((p) => p.kind === k && p.level === lv).map((p) =>
                    <PolicyRow key={`${k}-${lv}`} p={p} onSaved={() => setVersion((v) => v + 1)} />))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      )}
    </Card>
  )
}

function PolicyRow({ p, onSaved }: { p: SlaPolicy; onSaved: () => void }) {
  const [v, setV] = useState({ ...p })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const dirty = FIELDS.some(([f]) => v[f] !== p[f])

  async function save() {
    setBusy(true)
    setErr(null)
    try {
      await sla.setPolicy(v)
      onSaved()
    } catch (e) {
      setErr((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <tr className="border-t border-slate-100">
      <td className="py-1.5 font-semibold capitalize">{p.level}</td>
      {FIELDS.map(([f, label]) => (
        <td key={f} className="pr-2">
          {p[f] === null ? <span className="text-slate-300">—</span> : (
            <input aria-label={`${p.kind} ${p.level} ${label}`} type="number" min={f.startsWith('escalate') ? 0 : 1} value={v[f] ?? ''}
              onChange={(e) => setV({ ...v, [f]: Number(e.target.value) })} className={`${field} !mt-0 !w-24`} />
          )}
          {p[f] !== null && <div className="text-[10px] text-slate-400">{span(v[f] ?? 0)}</div>}
        </td>
      ))}
      <td className="whitespace-nowrap py-1.5 text-right">
        <button type="button" disabled={!dirty || busy} onClick={save} className={primary}>Save</button>
        {err && <div className="mt-1 max-w-[200px] text-[11px] text-red-600">{err}</div>}
      </td>
    </tr>
  )
}
