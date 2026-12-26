import { AlertOctagon, ArrowUpCircle, Bot, Check, Loader2, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { agents, escalation, incidents, users, type EmergencyAction, type EscalationLevel, type EscalationRule, type Incident, type Role } from '../api'
import { useAuth, useMe, usePeople } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { field } from './incidentUi'
import { Card, Loading, Notice } from './ui'

const btn = 'rounded-lg px-3.5 py-2 text-sm font-semibold transition disabled:opacity-50'
const small = 'rounded-lg bg-water-400 px-3 py-1.5 text-[12px] font-semibold text-navy transition hover:bg-water-500 disabled:opacity-50'
const WHY = { response: 'not acknowledged in time', resolution: 'resolution SLA passed', manual: 'manual escalation' }

/** Who this incident is with in the hierarchy, its running timer, acknowledge / escalate, and the history. */
export function EscalationCard({ i, onChanged }: { i: Incident; onChanged: () => void }) {
  const me = useMe()
  const { can } = useAuth()
  const { nameOf } = usePeople()
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [allHistory, setAllHistory] = useState(false)
  const e = i.escalation
  if (!e) return null
  const history = i.escalations ?? []
  const earlier = Math.max(history.length - 5, 0) // oldest first, so the latest five stay visible
  const ownOrFree = can('incident.assign') || !i.assigned_to || i.assigned_to.toLowerCase() === me.username.toLowerCase()
  const canAck = !e.stopped && !i.acknowledged_at && can('incident.work') && ownOrFree
  const canEscalate = e.can_escalate && can('incident.escalate') && ownOrFree

  async function run(fn: () => Promise<Incident>) {
    setBusy(true)
    setErr(null)
    try {
      await fn()
      setNote('')
      onChanged()
    } catch (x) {
      setErr((x as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Escalation">
      <div className="text-[13px]">
        <div className="font-semibold text-ink">Level {e.level}: <span data-notranslate>{e.level_name}</span></div>
        <div className="mt-1 text-slate-500">
          {i.acknowledged_at
            ? <>Acknowledged by {nameOf(i.acknowledged_by)} · {formatIST(i.acknowledged_at)}</>
            : <span className={e.stopped ? '' : 'font-medium text-red-700'}>Not acknowledged</span>}
        </div>
        <div className="mt-1 text-slate-500">
          {e.stopped ? 'Timers stopped: the incident is resolved.'
            : e.next_at ? <>Moves to <span data-notranslate>{e.next_level_name}</span> at {formatIST(e.next_at)} if {e.next_reason === 'response' ? 'not acknowledged' : 'not resolved'}.</>
            : 'No further automatic escalation.'}
        </div>
      </div>

      {canAck && (
        <button type="button" disabled={busy} onClick={() => run(() => incidents.act(i.ref, { action: 'acknowledge' }))}
          className={`${btn} mt-3 w-full bg-emerald-600 text-white hover:bg-emerald-700`}>
          <Check size={14} className="mr-1 inline" />Acknowledge
        </button>
      )}
      {canEscalate && (
        <div className="mt-3 flex gap-2">
          <input value={note} onChange={(x) => setNote(x.target.value)} placeholder="Why escalate?" className={field} />
          <button type="button" disabled={busy || note.trim().length < 3} onClick={() => run(() => incidents.escalate(i.ref, e.level, note.trim()))}
            className={`${btn} mt-1 shrink-0 border border-red-200 bg-white text-red-700 hover:bg-red-50`}>
            <ArrowUpCircle size={14} className="mr-1 inline" />Escalate
          </button>
        </div>
      )}
      {err && <div className="mt-3"><Notice kind="error">{err}</Notice></div>}

      {history.length > 0 && (
        <div className="mt-4 border-t border-slate-100 pt-3 text-[12px]">
          {earlier > 0 && (
            <button type="button" aria-expanded={allHistory} onClick={() => setAllHistory(!allHistory)}
              className="mb-2.5 text-[12px] font-semibold text-water-700 hover:underline">
              {allHistory ? 'Show less' : `Show more (${earlier} earlier)`}
            </button>
          )}
          <ul className="space-y-2.5">
          {history.slice(allHistory ? 0 : earlier).map((h) => (
            <li key={h.id}>
              <div className="font-semibold text-ink">Level {h.level} <span data-notranslate>{h.level_name}</span> · {WHY[h.reason]}</div>
              <div className="text-slate-500">{formatIST(h.created_at)} · by {h.escalated_by ? nameOf(h.escalated_by) : 'automatic timer'}{h.owner && <> · owner then: {nameOf(h.owner)}</>}</div>
              <div className="text-slate-500">Told: {h.notified.length ? h.notified.map(nameOf).join(', ') : 'nobody was available'}</div>
              {h.note && <div className="whitespace-pre-wrap text-slate-600" data-notranslate>{h.note}</div>}
            </li>
          ))}
          </ul>
        </div>
      )}
    </Card>
  )
}

/** First actions from fixed rules, the affected assets, and optional AI advice. Recommendations only. */
export function EmergencyCard({ i, working, onChanged }: { i: Incident; working: boolean; onChanged: () => void }) {
  const me = useMe()
  const { can } = useAuth()
  const [tick, setTick] = useState(0)
  const res = useLoad(() => agents.emergency(i.ref), `${i.ref}|${i.status}|${tick}`)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const owner = (i.assigned_to ?? '').toLowerCase() === me.username.toLowerCase()
  const canRequest = working && (can('incident.assign') || (owner && can('incident.work')))
  const d = res.data

  async function run(fn: () => Promise<unknown>, after: () => void) {
    setBusy(true)
    setErr(null)
    try {
      await fn()
      after()
    } catch (x) {
      setErr((x as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const list = (actions: EmergencyAction[]) => (
    <ul className="space-y-2">
      {actions.map((a, n) => {
        const task = a.action.slice(0, 500)
        const asked = i.work_orders?.some((w) => w.task === task && w.status !== 'cancelled')
        return (
          <li key={n} className="rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-[13px]">
            <div className="flex flex-wrap items-center gap-2 text-[11px] font-semibold uppercase tracking-wide">
              <span className={a.priority === 'immediate' ? 'text-red-700' : 'text-slate-500'}>{a.priority}</span>
              {a.equipment_control && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700 ring-1 ring-inset ring-amber-600/20">needs approval</span>}
            </div>
            <div className="mt-0.5 text-ink" data-notranslate>{a.action}</div>
            <div className="text-[12px] text-slate-500" data-notranslate>{a.why}</div>
            {a.equipment_control && canRequest && (
              <button type="button" disabled={busy || asked} className={`${small} mt-2`}
                onClick={() => run(() => incidents.addWorkOrder(i.ref, { task, equipment_control: true }), onChanged)}>
                {asked ? 'Requested: see work orders' : 'Request approval'}
              </button>
            )}
          </li>
        )
      })}
    </ul>
  )

  const action = can('incident.work') && working && d?.ai_enabled ? (
    <button type="button" disabled={busy} onClick={() => run(() => agents.emergencyAdvice(i.ref), () => setTick((t) => t + 1))}
      className="flex items-center gap-1.5 rounded-md bg-gradient-to-r from-navy to-water-600 px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-60">
      {busy ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />} {d.ai ? 'Ask AI again' : 'Ask AI'}
    </button>
  ) : null

  return (
    <Card title={<><AlertOctagon size={14} /> Emergency recommendations</>} action={action}>
      {res.error ? <Notice kind="error">{res.error}</Notice> : !d ? <Loading /> : (
        <div className="space-y-3">
          <p className="text-[12px] text-slate-500">
            {d.severity} severity · <span data-notranslate>{[d.assets.site, d.assets.device].filter(Boolean).join(' · ') || 'no asset linked'}</span>
            {' '}· {d.assets.open_alerts.length} open alerts · {d.assets.other_incidents.length} other open incidents here
            {d.assets.downstream.length > 0 && <> · downstream (not confirmed): <span data-notranslate>{d.assets.downstream.join(', ')}</span></>}
          </p>
          {d.assets.readings.length > 0 && (
            <div className="flex flex-wrap gap-1.5 text-[11px]" data-notranslate>
              {d.assets.readings.slice(0, 8).map((r) => (
                <span key={`${r.device}-${r.tag}`} title={formatIST(r.ts)}
                  className={`rounded-md px-2 py-1 ring-1 ring-inset ${r.reliable ? 'bg-white text-slate-700 ring-slate-200' : 'bg-amber-50 text-amber-800 ring-amber-200'}`}>
                  {r.tag}: {r.value ?? '—'} {r.unit ?? ''}{r.reliable ? '' : ' (unreliable)'}
                </span>
              ))}
            </div>
          )}
          {list(d.actions)}
          {d.ai && (
            <div className="border-t border-slate-100 pt-3">
              <div className="mb-1 flex items-center gap-1.5 text-[12px] font-semibold text-slate-500"><Bot size={14} /> AI advice · {formatIST(d.ai.created_at)}</div>
              <p className="mb-2 text-[13px]" data-notranslate>{d.ai.summary}</p>
              {d.ai.safety_note && <div className="mb-2"><Notice kind="warn">{d.ai.safety_note}</Notice></div>}
              {list(d.ai.actions)}
            </div>
          )}
          {err && <Notice kind="error">{err}</Notice>}
          <p className="text-[11px] text-slate-500">WaterGrid never operates equipment. Work marked "needs approval" can only be done after a second, authorised person approves it.</p>
        </div>
      )}
    </Card>
  )
}

/** Administrators: the three levels and the per-severity rules. Response and resolution times live in SLA settings. */
export function EscalationSettings() {
  const [version, setVersion] = useState(0)
  const res = useLoad(escalation.settings, version)
  const roles = useLoad(() => users.roles())
  const reload = () => setVersion((v) => v + 1)
  return (
    <Card title="Escalation hierarchy (administrators)">
      {res.error ? <Notice kind="error">{res.error}</Notice> : !res.data || !roles.data ? <Loading /> : (
        <div className="space-y-5">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-[12px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-1">Level</th><th>Name</th><th>Role told</th><th>If nobody has that role</th><th /></tr>
              </thead>
              <tbody>{res.data.levels.map((l) => <LevelRow key={JSON.stringify(l)} l={l} roles={roles.data!} onSaved={reload} />)}</tbody>
            </table>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-[12px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-1">Severity</th><th>Starts at</th><th>Goes up to</th><th>Start level must acknowledge in</th>
                  <th>Level 2 must acknowledge in (min)</th><th>Resolution SLA</th><th>Also tell level above</th><th /></tr>
              </thead>
              <tbody>{res.data.rules.map((r) => <RuleRow key={JSON.stringify(r)} r={r} levels={res.data!.levels} onSaved={reload} />)}</tbody>
            </table>
          </div>
          <p className="text-[11px] text-slate-500">
            Acknowledgement and resolution times, and the waits after a missed resolution SLA, are set for incidents under SLA settings below.
            Level 2 also waits this long when an incident starts above it. Changes apply to open incidents straight away.
          </p>
        </div>
      )}
    </Card>
  )
}

function useSave(save: () => Promise<unknown>, onSaved: () => void) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const run = async () => {
    setBusy(true)
    setErr(null)
    try {
      await save()
      onSaved()
    } catch (e) {
      setErr((e as Error).message)
    }
    setBusy(false)
  }
  return { busy, err, run }
}

function LevelRow({ l, roles, onSaved }: { l: EscalationLevel; roles: Role[]; onSaved: () => void }) {
  const [v, setV] = useState(l)
  const s = useSave(() => escalation.setLevel(v), onSaved)
  const dirty = v.name !== l.name || v.role !== l.role || v.fallback_role !== l.fallback_role
  const select = (k: 'role' | 'fallback_role', label: string) => (
    <select aria-label={`Level ${l.level} ${label}`} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} className={`${field} !mt-0`}>
      {roles.filter((r) => r.permissions.includes('incident.work')).map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
    </select>
  )
  return (
    <tr className="border-t border-slate-100">
      <td className="py-1.5 font-semibold">{l.level}</td>
      <td className="pr-2"><input aria-label={`Level ${l.level} name`} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} className={`${field} !mt-0`} /></td>
      <td className="pr-2">{select('role', 'role')}</td>
      <td className="pr-2">{select('fallback_role', 'fallback role')}</td>
      <td className="text-right">
        <button type="button" disabled={!dirty || s.busy || v.name.trim().length < 2} onClick={s.run} className={small}>Save</button>
        {s.err && <div className="mt-1 max-w-[220px] text-[11px] text-red-600">{s.err}</div>}
      </td>
    </tr>
  )
}

const mins = (m: number) => {
  if (m < 60) return `${m} min`
  if (m < 1440) return `${+(m / 60).toFixed(1)} h`
  const d = +(m / 1440).toFixed(1)
  return d === 1 ? '1 day' : `${d} days`
}

function RuleRow({ r, levels, onSaved }: { r: EscalationRule; levels: EscalationLevel[]; onSaved: () => void }) {
  const [v, setV] = useState(r)
  const s = useSave(() => escalation.setRule(v), onSaved)
  const dirty = v.start_level !== r.start_level || v.max_level !== r.max_level ||
    v.level2_ack_minutes !== r.level2_ack_minutes || v.notify_next_level !== r.notify_next_level
  const select = (k: 'start_level' | 'max_level', label: string) => (
    <select aria-label={`${r.severity} ${label}`} value={v[k]} onChange={(e) => setV({ ...v, [k]: Number(e.target.value) })} className={`${field} !mt-0`}>
      {levels.map((l) => <option key={l.level} value={l.level}>{l.name}</option>)}
    </select>
  )
  return (
    <tr className="border-t border-slate-100">
      <td className="py-1.5 font-semibold capitalize">{r.severity}</td>
      <td className="pr-2">{select('start_level', 'starting level')}</td>
      <td className="pr-2">{select('max_level', 'highest level')}</td>
      <td className="pr-2">{mins(r.response_minutes)}</td>
      <td className="pr-2"><input aria-label={`${r.severity} level 2 acknowledgement minutes`} type="number" min={1} value={v.level2_ack_minutes}
        onChange={(e) => setV({ ...v, level2_ack_minutes: Number(e.target.value) })} className={`${field} !mt-0 !w-24`} /></td>
      <td className="pr-2">{mins(r.resolution_minutes)}</td>
      <td><input aria-label={`${r.severity} also tell the level above`} type="checkbox" checked={v.notify_next_level}
        onChange={(e) => setV({ ...v, notify_next_level: e.target.checked })} className="accent-water-600" /></td>
      <td className="text-right">
        <button type="button" disabled={!dirty || s.busy} onClick={s.run} className={small}>Save</button>
        {s.err && <div className="mt-1 max-w-[220px] text-[11px] text-red-600">{s.err}</div>}
      </td>
    </tr>
  )
}
