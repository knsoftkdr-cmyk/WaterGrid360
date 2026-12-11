import { ArrowLeft, Camera, CheckCircle2, FileText, Gauge, Link2, MessageSquare, ShieldCheck, StickyNote } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { incidents, type Incident } from '../api'
import { ago, CATEGORY_LABEL, field, SeverityPill, StatusPill, Stepper } from '../components/incidentUi'
import { Card, Loading, Notice } from '../components/ui'
import { useAuth, useMe, usePeople } from '../auth'
import { formatIST, useLoad } from '../hooks'

const KIND_ICON: Record<string, ReactNode> = {
  note: <StickyNote size={14} />, photo: <Camera size={14} />, reading: <Gauge size={14} />, document: <FileText size={14} />, link: <Link2 size={14} />,
}
const btn = 'rounded-lg px-3.5 py-2 text-sm font-semibold transition disabled:opacity-50'

export function IncidentDetail() {
  const { ref = '' } = useParams()
  const [version, setVersion] = useState(0)
  const res = useLoad(() => incidents.get(ref), `${ref}|${version}`)
  const me = useMe()
  const { can } = useAuth()
  const { people, nameOf } = usePeople()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [assignee, setAssignee] = useState('')
  const [resolution, setResolution] = useState('')
  const [ev, setEv] = useState({ kind: 'note', description: '', url: '' })
  const i = res.data

  if (res.error) return <Notice kind="error">{res.error}</Notice>
  if (!i) return <Loading />

  async function run(fn: () => Promise<Incident>, reset: () => void = () => {}) {
    setErr(null)
    setBusy(true)
    try {
      await fn()
      reset()
      setVersion((v) => v + 1)
    } catch (e) {
      setErr((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const act = (action: string, extra: { note?: string; assigned_to?: string; resolution?: string } = {}) =>
    run(() => incidents.act(i.ref, { action, ...extra }), () => { setNote(''); setAssignee(''); setResolution('') })
  const addEvidence = () => run(
    () => incidents.evidence(i.ref, { kind: ev.kind, description: ev.description.trim(), url: ev.url.trim() || undefined }),
    () => setEv({ kind: 'note', description: '', url: '' }),
  )
  const working = ['open', 'assigned', 'in_progress'].includes(i.status)
  const ownFix = !!i.resolved_by && i.resolved_by.toLowerCase() === me.username.toLowerCase()
  const mine = (i.assigned_to ?? '').toLowerCase() === me.username.toLowerCase()
  // Operators work only on what is assigned to them; engineers can step in on any incident.
  const canDo = can('incident.work') && (can('incident.assign') || mine)
  const canApprove = can('incident.approve')

  return (
    <>
      <Link to="/incidents" className="mb-3 inline-flex items-center gap-1 text-[13px] text-water-600 hover:underline"><ArrowLeft size={14} /> All incidents</Link>

      <div className="mb-5 animate-fade-up rounded-xl bg-gradient-to-r from-navy to-water-600 p-5 text-white shadow-lg">
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span className="font-mono text-water-200">{i.ref}</span>
          <SeverityPill severity={i.severity} />
          <StatusPill status={i.status} />
          <span className="text-white/60">· {CATEGORY_LABEL[i.category] ?? i.category}</span>
        </div>
        <h1 className="mt-2 text-xl font-semibold">{i.title}</h1>
        <p className="mt-1 text-[13px] text-white/70">
          Raised by {nameOf(i.reported_by)} · {formatIST(i.created_at)}
          {i.site_code && <> · <Link to={`/sites/${i.site_code}`} className="text-water-200 hover:underline">{i.site_name}</Link></>}
          {i.device_code && <> · <Link to={`/devices/${i.device_code}`} className="text-water-200 hover:underline">{i.device_name}</Link></>}
        </p>
      </div>

      <div className="mb-5 rounded-xl border border-slate-200 bg-white px-6 pb-3 pt-5 shadow-sm"><Stepper status={i.status} /></div>

      <div className="grid gap-5 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          <Card title="Details">
            <dl className="grid grid-cols-[140px_1fr] gap-x-4 gap-y-2.5 text-[13px]">
              <dt className="text-slate-500">What happened</dt><dd className="whitespace-pre-wrap">{i.description || <span className="text-slate-400">—</span>}</dd>
              <dt className="text-slate-500">Owner</dt><dd>{i.assigned_to ? nameOf(i.assigned_to) : <span className="text-slate-400">unassigned</span>}{mine && <span className="ml-1.5 rounded-full bg-water-200/60 px-1.5 text-[11px] text-navy">you</span>}</dd>
              <dt className="text-slate-500">Resolution</dt><dd className="whitespace-pre-wrap">{i.resolution ?? <span className="text-slate-400">not yet</span>}{i.resolved_by && <span className="text-slate-500"> (by {nameOf(i.resolved_by)})</span>}</dd>
              <dt className="text-slate-500">Approved by</dt><dd>{i.approved_by ? nameOf(i.approved_by) : <span className="text-slate-400">—</span>}{i.closed_at && <span className="text-slate-500"> · closed {formatIST(i.closed_at)}</span>}</dd>
              {i.quality_issue_id && <><dt className="text-slate-500">Data quality issue</dt><dd><Link to={`/quality?issue=${i.quality_issue_id}`} className="text-water-600 hover:underline">Open the linked issue →</Link></dd></>}
            </dl>
          </Card>

          <Card title={`Evidence (${i.evidence?.length ?? 0})`}>
            <ul className="space-y-2.5">
              {(i.evidence ?? []).map((e) => (
                <li key={e.id} className="flex gap-3 rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-[13px]">
                  <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-water-100 text-water-700">{KIND_ICON[e.kind]}</span>
                  <div className="min-w-0 flex-1">
                    <div className="whitespace-pre-wrap text-ink">{e.description}</div>
                    {e.url && <a href={e.url} target="_blank" rel="noreferrer noopener" className="break-all text-[12px] text-water-600 hover:underline">{e.url}</a>}
                    <div className="mt-0.5 text-[11px] text-slate-400">{e.kind} · {nameOf(e.actor)} · {formatIST(e.at)}</div>
                  </div>
                </li>
              ))}
              {!i.evidence?.length && <li className="text-[13px] text-slate-400">No evidence yet. At least one item is needed before sending for approval.</li>}
            </ul>
            {working && canDo && (
              <div className="mt-4 grid gap-2 border-t border-slate-100 pt-4 sm:grid-cols-[130px_1fr]">
                <select value={ev.kind} onChange={(e) => setEv({ ...ev, kind: e.target.value })} className={field}>
                  {['note', 'photo', 'reading', 'document', 'link'].map((k) => <option key={k}>{k}</option>)}
                </select>
                <input value={ev.description} onChange={(e) => setEv({ ...ev, description: e.target.value })} placeholder="e.g. Manual DPD test: 0.8 mg/L free chlorine" className={field} />
                <span />
                <div className="flex gap-2">
                  <input value={ev.url} onChange={(e) => setEv({ ...ev, url: e.target.value })} placeholder="Link to photo / file (optional, https://…)" className={field} />
                  <button type="button" disabled={busy || ev.description.trim().length < 3} onClick={addEvidence} className={`${btn} mt-1 shrink-0 bg-navy text-white hover:bg-water-600`}>Add</button>
                </div>
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-5">
          <Card title="Actions">
            <p className="text-xs text-slate-500">Acting as <b className="text-navy">{me.full_name}</b> · {me.role_name}</p>
            {!can('incident.work') && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[12px] text-slate-600">Your role can view incidents but not change them.</p>}
            {can('incident.work') && !canDo && working && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[12px] text-slate-600">This incident is assigned to {i.assigned_to ? nameOf(i.assigned_to) : 'nobody yet'}. You can comment; an engineer can assign it to you.</p>}

            {working && can('incident.assign') && (
              <div className="mt-4 flex gap-2">
                <select value={assignee} onChange={(e) => setAssignee(e.target.value)} className={field}>
                  <option value="">{i.assigned_to ? 'Reassign to…' : 'Assign to…'}</option>
                  {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name} ({p.role})</option>)}
                </select>
                <button type="button" disabled={busy || !assignee} onClick={() => act('assign', { assigned_to: assignee })} className={`${btn} mt-1 shrink-0 bg-water-400 text-navy hover:bg-water-500`}>{i.assigned_to ? 'Reassign' : 'Assign'}</button>
              </div>
            )}
            {i.status === 'assigned' && canDo && (
              <button type="button" disabled={busy} onClick={() => act('start')} className={`${btn} mt-3 w-full bg-navy text-white hover:bg-water-600`}>Start work</button>
            )}
            {i.status === 'in_progress' && canDo && (
              <div className="mt-4 rounded-lg bg-slate-50 p-3">
                <label className="block text-xs text-slate-500">What was done (resolution)
                  <textarea value={resolution} onChange={(e) => setResolution(e.target.value)} rows={3} placeholder="e.g. Cleaned and recalibrated the chlorine probe" className={field} />
                </label>
                <button type="button" disabled={busy} onClick={() => act('submit', { resolution: resolution.trim() })} className={`${btn} mt-2 w-full bg-violet-600 text-white hover:bg-violet-700`}>Send for approval</button>
              </div>
            )}
            {i.status === 'pending_approval' && !canApprove && (
              <p className="mt-4 rounded-lg bg-violet-50 p-3 text-[12px] text-violet-700">Waiting for an engineer to approve the fix.</p>
            )}
            {i.status === 'pending_approval' && canApprove && (
              <div className="mt-4 rounded-lg bg-violet-50 p-3">
                <div className="mb-2 flex items-center gap-1.5 text-[12px] font-semibold text-violet-700"><ShieldCheck size={14} /> Second-person approval</div>
                {ownFix && <p className="mb-2 text-[12px] text-violet-700">You sent this fix, so someone else must approve it.</p>}
                <button type="button" disabled={busy || ownFix} onClick={() => act('approve', { note: note.trim() || undefined })} className={`${btn} w-full bg-emerald-600 text-white hover:bg-emerald-700`}>
                  <CheckCircle2 size={14} className="mr-1 inline" />Approve & close
                </button>
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Reason, needed to send back" className={field} />
                <button type="button" disabled={busy} onClick={() => act('reject', { note: note.trim() })} className={`${btn} mt-1 w-full border border-red-200 bg-white text-red-700 hover:bg-red-50`}>Send back</button>
              </div>
            )}
            {i.status === 'closed' && canApprove && (
              <div className="mt-4">
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Reason to reopen" className={field} />
                <button type="button" disabled={busy} onClick={() => act('reopen', { note: note.trim() })} className={`${btn} mt-1 w-full border border-slate-200 hover:bg-slate-50`}>Reopen</button>
              </div>
            )}
            {i.status !== 'pending_approval' && i.status !== 'closed' && can('incident.work') && (
              <div className="mt-4 flex gap-2 border-t border-slate-100 pt-4">
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a comment" className={field} />
                <button type="button" disabled={busy || !note.trim()} onClick={() => act('comment', { note: note.trim() })} className={`${btn} mt-1 shrink-0 border border-slate-200 hover:bg-slate-50`}><MessageSquare size={14} /></button>
              </div>
            )}
            {err && <div className="mt-3"><Notice kind="error">{err}</Notice></div>}
          </Card>

          <Card title="Audit trail">
            <ol className="relative space-y-4 border-l-2 border-water-200 pl-5">
              {(i.events ?? []).map((e, n) => (
                <li key={n} className="relative animate-fade-up text-[13px]" style={{ animationDelay: `${n * 40}ms` }}>
                  <span className={`absolute -left-[27px] mt-1 h-3 w-3 rounded-full ring-2 ring-white ${e.to_status === 'closed' ? 'bg-emerald-500' : e.action === 'reject' ? 'bg-red-500' : 'bg-water-500'}`} />
                  <div><b className="font-semibold text-ink">{e.action}</b> <span className="text-slate-500">by {nameOf(e.actor)}</span></div>
                  <div className="text-[11px] text-slate-400" title={formatIST(e.at)}>{ago(e.at)}{e.from_status !== e.to_status && e.to_status ? ` · ${e.from_status ?? 'new'} → ${e.to_status}` : ''}</div>
                  {e.note && <div className="mt-0.5 whitespace-pre-wrap text-slate-600">{e.note}</div>}
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>
    </>
  )
}
