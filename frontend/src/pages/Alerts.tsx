import { AlertOctagon, AlertTriangle, Bell, CheckCircle2, ClipboardList, Info, RefreshCw, Save } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { alerts, type AlertRow, type AlertRule, type AlertSeverity } from '../api'
import { useAuth, usePeople } from '../auth'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, timeAgo, useLoad } from '../hooks'

const SEV: Record<AlertSeverity, { label: string; chip: string; icon: ReactNode }> = {
  critical: { label: 'Critical', chip: 'bg-red-50 text-red-700 ring-red-600/20', icon: <AlertOctagon size={14} className="text-red-600" /> },
  warning: { label: 'Warning', chip: 'bg-amber-50 text-amber-700 ring-amber-600/20', icon: <AlertTriangle size={14} className="text-amber-500" /> },
  info: { label: 'Info', chip: 'bg-sky-50 text-sky-700 ring-sky-600/20', icon: <Info size={14} className="text-sky-600" /> },
}
const STATUS: Record<AlertRow['status'], string> = {
  active: 'bg-red-50 text-red-700 ring-red-600/20',
  acknowledged: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  cleared: 'bg-slate-100 text-slate-600 ring-slate-500/20',
}
const chip = 'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset'

export function Alerts() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'rules' ? 'rules' : 'alerts'
  const go = (t: string) => setParams(t === 'rules' ? { tab: 'rules' } : {})
  return (
    <>
      <PageHeader title="Alerts"
        subtitle="Readings checked against limits every few minutes. An alert only tells people; WaterGrid never switches pumps or valves.">
        <div className="flex rounded-lg bg-white p-1 shadow-sm ring-1 ring-slate-200">
          {[['alerts', 'Alerts'], ['rules', 'Rules and limits']].map(([k, l]) => (
            <button key={k} type="button" onClick={() => go(k)}
              className={`rounded-md px-3 py-1.5 text-[13px] font-medium transition ${tab === k ? 'bg-navy text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{l}</button>
          ))}
        </div>
      </PageHeader>
      {tab === 'alerts' ? <AlertList /> : <Rules />}
    </>
  )
}

// ---------------------------------------------------------------- alert list
function AlertList() {
  const { can } = useAuth()
  const { nameOf } = usePeople()
  const [status, setStatus] = useState('open')
  const [version, setVersion] = useState(0)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ kind: 'info' | 'error'; text: string } | null>(null)
  const list = useLoad(() => alerts.list(status), `${status}-${version}`, 60_000)
  const summary = useLoad(alerts.summary, version, 60_000)
  const reload = () => setVersion((v) => v + 1)

  const run = async (key: string, fn: () => Promise<string | void>, ok: string) => {
    setBusy(key)
    setMsg(null)
    try {
      const text = await fn()
      setMsg({ kind: 'info', text: text || ok })
      reload()
      window.dispatchEvent(new Event('wg:alerts-changed'))
    } catch (e) {
      setMsg({ kind: 'error', text: (e as Error).message })
    } finally {
      setBusy(null)
    }
  }

  const count = (st: string, sev?: string) =>
    (summary.data?.rows ?? []).filter((r) => r.status === st && (!sev || r.severity === sev)).reduce((a, r) => a + r.n, 0)

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Need attention" value={count('active')} hint="active, nobody has acknowledged" tone={count('active') ? 'bad' : 'good'} />
        <Stat label="Critical" value={count('active', 'critical') + count('acknowledged', 'critical')} hint="active or acknowledged" tone={count('active', 'critical') + count('acknowledged', 'critical') ? 'bad' : 'good'} />
        <Stat label="Acknowledged" value={count('acknowledged')} hint="someone is looking at it" />
        <div className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Last checked</p>
          <p className="mt-1 text-[15px] font-semibold text-ink">{summary.data?.last_run ? timeAgo(summary.data.last_run) : 'not yet'}</p>
          {can('alerts.manage') && (
            <button type="button" disabled={busy === 'eval'}
              onClick={() => run('eval', async () => {
                const r = await alerts.evaluate()
                return `Checked: ${r.raised} new, ${r.updated} still on, ${r.cleared} cleared, ${r.incidents} incident(s) opened.`
              }, 'Checked')}
              className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-navy px-2.5 py-1 text-[12px] font-medium text-white hover:bg-navy/90 disabled:opacity-50">
              <RefreshCw size={13} className={busy === 'eval' ? 'animate-spin' : ''} /> Check now
            </button>
          )}
        </div>
      </div>

      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}

      <Card title="Alerts" action={
        <select value={status} onChange={(e) => setStatus(e.target.value)}
          className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[12.5px]">
          <option value="open">Open (active + acknowledged)</option>
          <option value="active">Active only</option>
          <option value="acknowledged">Acknowledged</option>
          <option value="cleared">Cleared (history)</option>
          <option value="all">All</option>
        </select>
      }>
        {list.error && <Notice kind="error">{list.error}</Notice>}
        {!list.data ? <Loading /> : list.data.length === 0 ? (
          <p className="flex items-center gap-2 py-6 text-sm text-slate-500"><CheckCircle2 size={16} className="text-emerald-500" />No alerts here.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-2 pr-3">Severity</th><th className="pr-3">What</th><th className="pr-3">Since</th><th className="pr-3">Status</th><th className="pr-3">Incident</th><th className="text-right">Action</th></tr>
              </thead>
              <tbody>
                {list.data.map((a) => (
                  <tr key={a.id} className="border-t border-slate-100 align-top">
                    <td className="py-2.5 pr-3"><span className={`${chip} ${SEV[a.severity].chip}`}>{SEV[a.severity].icon}{SEV[a.severity].label}</span></td>
                    <td className="pr-3">
                      <p className="font-medium text-ink">{a.rule_name}</p>
                      <p className="text-slate-600">{a.message}</p>
                      {a.tag_code && <p className="text-[11px] text-slate-400">{a.device_code} · {a.tag_code}</p>}
                    </td>
                    <td className="whitespace-nowrap pr-3 text-slate-600" title={`Raised in WaterGrid ${formatIST(a.raised_at)}`}>
                      {formatIST(a.started_at)}
                      {a.cleared_at && <p className="text-[11px] text-slate-400">cleared {formatIST(a.cleared_at)}</p>}
                    </td>
                    <td className="pr-3">
                      <span className={`${chip} ${STATUS[a.status]}`}>{a.status}</span>
                      {a.acknowledged_by && <p className="mt-0.5 text-[11px] text-slate-400">by {nameOf(a.acknowledged_by)}</p>}
                      {(() => {
                        const v = (a as AlertRow & { verdict?: string | null }).verdict
                        return (
                          <div className="mt-1 flex gap-1">
                            {([['Real', false, 'marked real'], ['False alarm', true, 'marked false alarm']] as const).map(([label, isFalse, mark]) => (
                              <button key={label} type="button" aria-pressed={v === mark} disabled={!can('alerts.acknowledge') || busy === a.id + 'v'}
                                onClick={() => run(a.id + 'v', async () => { await alerts.verdict(a.id, isFalse) }, `Marked: ${label}`)}
                                className={`whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] ${v === mark ? 'border-navy bg-navy text-white' : 'border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{label}</button>
                            ))}
                          </div>
                        )
                      })()}
                    </td>
                    <td className="pr-3">
                      {a.incident_ref
                        ? <Link to={`/incidents/${a.incident_ref}`} className="inline-flex items-center gap-1 font-medium text-water-700 hover:underline"><ClipboardList size={13} />{a.incident_ref}</Link>
                        : <span className="text-slate-300">—</span>}
                      {a.incident_status && <p className="text-[11px] text-slate-400">{a.incident_status.replace('_', ' ')}{a.incident_status !== 'closed' && (a.incident_level ?? 1) > 1 ? ` · level ${a.incident_level}` : ''}{['open', 'assigned', 'in_progress'].includes(a.incident_status) && !a.incident_acknowledged_at ? ' · not acknowledged' : ''}</p>}
                    </td>
                    <td className="whitespace-nowrap text-right">
                      <div className="flex justify-end gap-1.5">
                        {a.status === 'active' && can('alerts.acknowledge') && (
                          <button type="button" disabled={busy === a.id}
                            onClick={() => run(a.id, async () => { await alerts.acknowledge(a.id) }, 'Alert acknowledged')}
                            className="rounded-md border border-slate-200 px-2.5 py-1 text-[12px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">Acknowledge</button>
                        )}
                        {a.status !== 'cleared' && (!a.incident_ref || a.incident_status === 'closed') && can('incident.create') && (
                          <button type="button" disabled={busy === a.id + 'i'}
                            onClick={() => run(a.id + 'i', async () => `Incident ${(await alerts.openIncident(a.id)).incident_ref} opened`, '')}
                            className="rounded-md bg-navy px-2.5 py-1 text-[12px] font-medium text-white hover:bg-navy/90 disabled:opacity-50">Open incident</button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <p className="flex items-start gap-1.5 text-[11px] text-slate-400">
        <Info size={12} className="mt-0.5 shrink-0" />
        Only good, real readings are checked (out-of-range, spike and sample readings are left to Data quality). An alert is raised when a reading stays past its limit for the rule's hold time, and clears when it comes back past the clear level for the same time.
      </p>
    </div>
  )
}

function Stat({ label, value, hint, tone }: { label: string; value: number; hint: string; tone?: 'good' | 'bad' }) {
  const color = tone === 'bad' ? 'text-red-600' : tone === 'good' ? 'text-emerald-600' : 'text-ink'
  return (
    <div className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</p>
      <p className="text-[11px] text-slate-400">{hint}</p>
    </div>
  )
}

// ---------------------------------------------------------------- rules
const KIND_TEXT: Record<AlertRule['kind'], string> = {
  below: 'Reading below',
  above: 'Reading above',
  state_on: 'Signal is on',
  power_no_flow: 'Daily energy at least (kWh), flow 0',
  energy_per_m3: 'Daily kWh/m³ above',
}

function Rules() {
  const { can } = useAuth()
  const editable = can('alerts.manage')
  const [version, setVersion] = useState(0)
  const rules = useLoad(alerts.rules, version)
  return (
    <div className="space-y-4">
      {!editable && <Notice>Only engineers and administrators can change limits. You can see them here.</Notice>}
      {rules.error && <Notice kind="error">{rules.error}</Notice>}
      {!rules.data ? <Loading /> : (
        <Card title="Rules">
          <div className="overflow-x-auto">
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Rule</th><th className="pr-3">Condition</th><th className="pr-3">Limit</th>
                  <th className="pr-3" title="Hysteresis: the reading must come back past this level to clear">Clear at</th>
                  <th className="pr-3" title="The condition must last this long before an alert is raised">Hold (min)</th>
                  <th className="pr-3">Severity</th><th className="pr-3">Auto incident</th><th className="pr-3">Assign to</th><th className="pr-3">On</th><th />
                </tr>
              </thead>
              <tbody>
                {rules.data.map((r) => <RuleRow key={r.code} rule={r} editable={editable} onSaved={() => setVersion((v) => v + 1)} />)}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-[11px] text-slate-400">
            Starting limits follow BIS 10500 for drinking water (chlorine at least 0.2 mg/L, turbidity up to 5 NTU, pH 6.5–8.5). Level limits are a starting point: set them per the scheme's design. Every change is recorded in the audit log.
          </p>
        </Card>
      )}
    </div>
  )
}

function RuleRow({ rule, editable, onSaved }: { rule: AlertRule; editable: boolean; onSaved: () => void }) {
  const { people, nameOf } = usePeople()
  const [d, setD] = useState(rule)
  const [err, setErr] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const set = <K extends keyof AlertRule>(k: K, v: AlertRule[K]) => setD({ ...d, [k]: v })
  const changed = (['threshold', 'clear_at', 'hold_minutes', 'severity', 'auto_incident', 'assign_to', 'enabled'] as const)
    .filter((k) => d[k] !== rule[k])
  const numeric = rule.kind !== 'state_on'
  const hasClear = rule.kind === 'below' || rule.kind === 'above'
  const timed = hasClear || rule.kind === 'state_on'
  const num = (v: string) => (v.trim() === '' ? null : Number(v))
  const input = 'w-20 rounded-md border border-slate-200 px-2 py-1 text-[12.5px] tabular-nums disabled:border-transparent disabled:bg-transparent'

  const save = async () => {
    setSaving(true)
    setErr(null)
    try {
      await alerts.updateRule(rule.code, Object.fromEntries(changed.map((k) => [k, d[k] ?? (k === 'assign_to' ? '' : null)])))
      onSaved()
    } catch (e) {
      setErr((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <tr className={`border-t border-slate-100 align-top ${d.enabled ? '' : 'opacity-60'}`}>
        <td className="py-2.5 pr-3">
          <p className="font-medium text-ink">{rule.name}</p>
          <p className="max-w-xs text-[11px] text-slate-500">{rule.description}</p>
          {rule.open_alerts > 0 && <p className="mt-0.5 inline-flex items-center gap-1 text-[11px] text-red-600"><Bell size={11} />{rule.open_alerts} open</p>}
          {((rule as AlertRule & { false_alarms?: number }).false_alarms ?? 0) > 0 && (
            <p className="mt-0.5 text-[11px] text-amber-700">{(rule as AlertRule & { false_alarms?: number }).false_alarms} marked false alarm. Check the limit.</p>
          )}
        </td>
        <td className="pr-3 text-slate-600">{KIND_TEXT[rule.kind]}{rule.quantity && rule.kind !== 'state_on' ? ` (${rule.quantity})` : ''}</td>
        <td className="pr-3">{numeric ? <input type="number" step="any" disabled={!editable} value={d.threshold ?? ''} onChange={(e) => set('threshold', num(e.target.value))} className={input} /> : <span className="text-slate-400">on</span>}</td>
        <td className="pr-3">{hasClear ? <input type="number" step="any" disabled={!editable} value={d.clear_at ?? ''} onChange={(e) => set('clear_at', num(e.target.value))} className={input} /> : <span className="text-slate-300">—</span>}</td>
        <td className="pr-3">{timed ? <input type="number" min={0} max={1440} disabled={!editable} value={d.hold_minutes} onChange={(e) => set('hold_minutes', Number(e.target.value))} className={input} /> : <span className="text-slate-400" title="Checked once a day for the last complete day">daily</span>}</td>
        <td className="pr-3">
          <select disabled={!editable} value={d.severity} onChange={(e) => set('severity', e.target.value as AlertSeverity)}
            className="rounded-md border border-slate-200 px-1.5 py-1 text-[12.5px] disabled:border-transparent disabled:bg-transparent disabled:appearance-none">
            <option value="info">Info</option><option value="warning">Warning</option><option value="critical">Critical</option>
          </select>
        </td>
        <td className="pr-3"><input type="checkbox" disabled={!editable} checked={d.auto_incident} onChange={(e) => set('auto_incident', e.target.checked)} className="h-4 w-4 accent-navy" /></td>
        <td className="pr-3">
          {editable ? (
            <select value={d.assign_to ?? ''} onChange={(e) => set('assign_to', e.target.value || null)} disabled={!d.auto_incident}
              className="max-w-[140px] rounded-md border border-slate-200 px-1.5 py-1 text-[12.5px] disabled:opacity-40">
              <option value="">Nobody (stays Open)</option>
              {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name}</option>)}
            </select>
          ) : <span className="text-slate-600">{d.assign_to ? nameOf(d.assign_to) : '—'}</span>}
        </td>
        <td className="pr-3"><input type="checkbox" disabled={!editable} checked={d.enabled} onChange={(e) => set('enabled', e.target.checked)} className="h-4 w-4 accent-navy" /></td>
        <td className="whitespace-nowrap text-right">
          {editable && changed.length > 0 && (
            <span className="inline-flex gap-1">
              <button type="button" onClick={() => { setD(rule); setErr(null) }} className="rounded-md px-2 py-1 text-[12px] text-slate-500 hover:bg-slate-100">Undo</button>
              <button type="button" disabled={saving} onClick={save}
                className="inline-flex items-center gap-1 rounded-md bg-navy px-2.5 py-1 text-[12px] font-medium text-white hover:bg-navy/90 disabled:opacity-50"><Save size={12} />Save</button>
            </span>
          )}
        </td>
      </tr>
      {(err || rule.updated_by) && (
        <tr><td colSpan={10} className="pb-2 text-[11px]">
          {err ? <span className="text-red-600">{err}</span> : <span className="text-slate-400">Last changed by {nameOf(rule.updated_by)} {timeAgo(rule.updated_at)}</span>}
        </td></tr>
      )}
    </>
  )
}
