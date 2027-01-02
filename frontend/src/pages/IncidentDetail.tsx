import { SpareParts } from '../components/SpareParts'
import { WorkOrderChecklist } from '../components/SopChecklist'
import { WaterQualityCard, waterQualityOf } from '../components/WaterQualityCard'
import { ArrowLeft, Camera, CheckCircle2, ClipboardCheck, FileText, Gauge, Link2, MessageSquare, Paperclip, ShieldCheck, StickyNote, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { incidents, type Incident, type WorkOrder } from '../api'
import { ago, CATEGORY_LABEL, field, SeverityPill, StatusPill, Stepper } from '../components/incidentUi'
import { Card, Loading, Notice } from '../components/ui'
import { AffectedArea } from '../components/Impact'
import { ClosureCheck } from '../components/ClosureCheck'
import { AiInvestigation } from '../components/AiInvestigation'
import { EmergencyCard, EscalationCard } from '../components/Escalation'
import { useAuth, useMe, usePeople } from '../auth'
import { formatIST, useLoad } from '../hooks'

const KIND_ICON: Record<string, ReactNode> = {
  note: <StickyNote size={14} />, photo: <Camera size={14} />, reading: <Gauge size={14} />, document: <FileText size={14} />, link: <Link2 size={14} />,
}
const VERDICT = { correct: 'correct', partly: 'partly correct', wrong: 'wrong' }
const btn = 'rounded-lg px-3.5 py-2 text-sm font-semibold transition disabled:opacity-50'

export function IncidentDetail() {
  const { ref = '' } = useParams()
  const [version, setVersion] = useState(0)
  const res = useLoad(() => incidents.get(ref), `${ref}|${version}`, 60_000)  // escalation can move while the page is open
  const me = useMe()
  const { can } = useAuth()
  const { people, nameOf } = usePeople()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [assignee, setAssignee] = useState('')
  const [resolution, setResolution] = useState('')
  const [cause, setCause] = useState('')
  const [verdict, setVerdict] = useState('')
  const [ev, setEv] = useState({ kind: 'note', description: '', url: '' })
  const [file, setFile] = useState<File | null>(null)
  const [fileKey, setFileKey] = useState(0)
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
  const act = (action: string, extra: { note?: string; assigned_to?: string; resolution?: string; confirmed_cause?: string; ai_verdict?: string } = {}) =>
    run(() => incidents.act(i.ref, { action, ...extra }), () => { setNote(''); setAssignee(''); setResolution(''); setCause(''); setVerdict('') })
  const addEvidence = () => run(
    () => file
      ? incidents.uploadEvidence(i.ref, file, ev.description.trim(), file.type === 'application/pdf' ? 'document' : 'photo')
      : incidents.evidence(i.ref, { kind: ev.kind, description: ev.description.trim(), url: ev.url.trim() || undefined }),
    () => { setEv({ kind: 'note', description: '', url: '' }); setFile(null); setFileKey((k) => k + 1) },
  )
  const pickFile = (f: File | null) => {
    setErr(null)
    if (f && !['image/jpeg', 'image/png', 'image/webp', 'application/pdf'].includes(f.type)) return setErr('Choose a JPG, PNG or WebP photo, or a PDF')
    if (f && f.size > 8 * 1024 * 1024) return setErr('The file is larger than 8 MB')
    setFile(f)
  }
  const investigated = (i.events ?? []).some((e) => e.action === 'AI investigation')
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
          <AffectedArea incidentRef={i.ref} />

          <WorkOrderChecklist incidentRef={i.ref} />

          <SpareParts query={`incident=${encodeURIComponent(i.ref)}`} request={`incident=${encodeURIComponent(i.ref)}`} />

          <WaterQualityCard incident={i} />
          <Card title="Details">
            <dl className="grid grid-cols-[140px_1fr] gap-x-4 gap-y-2.5 text-[13px]">
              <dt className="text-slate-500">What happened</dt><dd className="whitespace-pre-wrap">{i.description || <span className="text-slate-400">—</span>}</dd>
              <dt className="text-slate-500">Owner</dt><dd>{i.assigned_to ? nameOf(i.assigned_to) : <span className="text-slate-400">unassigned</span>}{mine && <span className="ml-1.5 rounded-full bg-water-200/60 px-1.5 text-[11px] text-navy">you</span>}</dd>
              <dt className="text-slate-500">Resolution</dt><dd className="whitespace-pre-wrap">{i.resolution ?? <span className="text-slate-400">not yet</span>}{i.resolved_by && <span className="text-slate-500"> (by {nameOf(i.resolved_by)})</span>}</dd>
              {i.cause_field && <><dt className="text-slate-500">Confirmed cause</dt><dd className="whitespace-pre-wrap">{i.confirmed_cause ?? <span className="text-slate-400">not yet</span>}{i.ai_verdict && <span className="text-slate-500"> · AI's cause: <span>{VERDICT[i.ai_verdict]}</span></span>}</dd></>}
              <dt className="text-slate-500">Approved by</dt><dd>{i.approved_by ? nameOf(i.approved_by) : <span className="text-slate-400">—</span>}{i.closed_at && <span className="text-slate-500"> · closed {formatIST(i.closed_at)}</span>}</dd>
              {i.quality_issue_id && <><dt className="text-slate-500">Data quality issue</dt><dd><Link to={`/quality?issue=${i.quality_issue_id}`} className="text-water-600 hover:underline">Open the linked issue →</Link></dd></>}
            </dl>
          </Card>

          {i.status !== 'closed' && <EmergencyCard i={i} working={working} onChanged={() => setVersion((v) => v + 1)} />}

          <AiInvestigation incidentRef={i.ref} working={working} onChanged={() => setVersion((v) => v + 1)} />

          <WorkOrders i={i} busy={busy} run={run} working={working} />

          <EvidenceCheck i={i} />

          <SimilarIncidents i={i} />

          <Card title={`Evidence (${i.evidence?.length ?? 0})`}>
            <ul className="space-y-2.5">
              {(i.evidence ?? []).map((e) => (
                <li key={e.id} className="flex gap-3 rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-[13px]">
                  <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-water-100 text-water-700">{KIND_ICON[e.kind]}</span>
                  <div className="min-w-0 flex-1">
                    <div className="whitespace-pre-wrap text-ink">{e.description}</div>
                    {e.filename && <EvidenceFile id={e.id} name={e.filename} type={e.content_type ?? ''} size={e.size_bytes ?? 0} />}
                    {e.url && <a href={e.url} target="_blank" rel="noreferrer noopener" className="break-all text-[12px] text-water-600 hover:underline">{e.url}</a>}
                    <div className="mt-0.5 text-[11px] text-slate-400">{e.kind} · {nameOf(e.actor)} · {formatIST(e.at)}</div>
                  </div>
                </li>
              ))}
              {!i.evidence?.length && <li className="text-[13px] text-slate-400">No evidence yet. At least one item is needed before sending for approval.</li>}
            </ul>
            {working && canDo && (
              <div className="mt-4 grid gap-2 border-t border-slate-100 pt-4 sm:grid-cols-[130px_minmax(0,1fr)]">
                <select value={file ? 'file' : ev.kind} disabled={!!file} onChange={(e) => setEv({ ...ev, kind: e.target.value })} className={field}>
                  {file && <option value="file">{file.type === 'application/pdf' ? 'document' : 'photo'}</option>}
                  {['note', 'photo', 'reading', 'document', 'link'].map((k) => <option key={k}>{k}</option>)}
                </select>
                <input value={ev.description} onChange={(e) => setEv({ ...ev, description: e.target.value })} placeholder="e.g. Manual DPD test: 0.8 mg/L free chlorine" className={field} />
                <span />
                <div className="flex min-w-0 flex-wrap gap-2">
                  {file ? (
                    <span className="mt-1 flex min-w-0 flex-1 basis-56 items-center gap-2 rounded-lg border border-water-200 bg-water-50 px-3 py-2 text-[12.5px] text-navy">
                      <Paperclip size={14} /><span className="truncate">{file.name}</span><span className="shrink-0 whitespace-nowrap text-slate-400">{(file.size / 1024).toFixed(0)} KB</span>
                      <button type="button" onClick={() => { setFile(null); setFileKey((k) => k + 1) }} className="ml-auto text-slate-400 hover:text-slate-600"><X size={14} /></button>
                    </span>
                  ) : (
                    <input value={ev.url} onChange={(e) => setEv({ ...ev, url: e.target.value })} placeholder="Link (optional, https://…)" className={`${field} min-w-0 flex-1 basis-56`} />
                  )}
                  <label className={`${btn} mt-1 inline-flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap border border-slate-200 bg-white text-slate-700 hover:bg-slate-50`} title="Attach a photo or PDF (max 8 MB)">
                    <Camera size={14} /> Photo / PDF
                    <input key={fileKey} type="file" accept="image/jpeg,image/png,image/webp,application/pdf" capture="environment" className="hidden"
                      onChange={(e) => pickFile(e.target.files?.[0] ?? null)} />
                  </label>
                  <button type="button" disabled={busy || ev.description.trim().length < 3} onClick={addEvidence} className={`${btn} mt-1 shrink-0 bg-navy text-white hover:bg-water-600`}>Add</button>
                </div>
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-5">
          <EscalationCard i={i} onChanged={() => setVersion((v) => v + 1)} />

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
                {i.cause_field && (
                  <label className="mb-2 block text-xs text-slate-500">Confirmed cause (what was actually wrong)
                    <textarea value={cause} onChange={(e) => setCause(e.target.value)} rows={2} placeholder="e.g. Outlet valve was left open" className={field} />
                  </label>
                )}
                {i.cause_field && investigated && (
                  <label className="mb-2 block text-xs text-slate-500">Was the AI's probable cause right?
                    <select value={verdict} onChange={(e) => setVerdict(e.target.value)} className={field}>
                      <option value="">Not checked</option><option value="correct">Correct</option><option value="partly">Partly correct</option><option value="wrong">Wrong</option>
                    </select>
                  </label>
                )}
                <label className="block text-xs text-slate-500">What was done (resolution)
                  <textarea value={resolution} onChange={(e) => setResolution(e.target.value)} rows={3} placeholder="e.g. Cleaned and recalibrated the chlorine probe" className={field} />
                </label>
                <button type="button" disabled={busy} onClick={() => act('submit', { resolution: resolution.trim(), confirmed_cause: cause.trim() || undefined, ai_verdict: verdict || undefined })} className={`${btn} mt-2 w-full bg-violet-600 text-white hover:bg-violet-700`}>Send for approval</button>
              </div>
            )}
            {i.status === 'pending_approval' && !canApprove && (
              <p className="mt-4 rounded-lg bg-violet-50 p-3 text-[12px] text-violet-700">Waiting for an engineer to approve the fix.</p>
            )}
            {i.status === 'pending_approval' && canApprove && (
              <div className="mt-4 rounded-lg bg-violet-50 p-3">
                <div className="mb-2 flex items-center gap-1.5 text-[12px] font-semibold text-violet-700"><ShieldCheck size={14} /> Second-person approval</div>
                {ownFix && <p className="mb-2 text-[12px] text-violet-700">You sent this fix, so someone else must approve it.</p>}
                <ClosureCheck incidentRef={i.ref} />
                <button type="button" disabled={busy || ownFix || waterQualityOf(i)?.eligible === false} onClick={() => act('approve', { note: note.trim() || undefined })} className={`${btn} w-full bg-emerald-600 text-white hover:bg-emerald-700`}>
                  <CheckCircle2 size={14} className="mr-1 inline" />Approve & close
                </button>
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Reason: needed to send back, or to close without normal readings" className={field} />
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

type PastIncident = {
  ref: string; title: string; resolution: string | null; approved_by: string; closed_at: string | null
  site_name: string | null; same_site: boolean; same_type: boolean; evidence_count: number
}

/** Task 67: approved and closed incidents like this one. */
function SimilarIncidents({ i }: { i: Incident }) {
  const { nameOf } = usePeople()
  const list = (i as Incident & { similar?: PastIncident[] }).similar ?? []
  return (
    <Card title={`Similar past incidents (${list.length})`}>
      <ul className="space-y-2.5">
        {list.map((p) => (
          <li key={p.ref} className="rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-[13px]">
            <Link to={`/incidents/${p.ref}`} className="font-semibold text-water-600 hover:underline">{p.ref} · {p.title}</Link>
            <div className="mt-1 whitespace-pre-wrap text-ink">What fixed it: {p.resolution ?? 'not recorded'}</div>
            <div className="mt-0.5 text-[11px] text-slate-400">
              {[p.same_site && 'same site', p.same_type && 'same type'].filter(Boolean).join(', ')} · {p.site_name ?? 'no site'} · {p.evidence_count} evidence · approved by {nameOf(p.approved_by)}{p.closed_at && ` · ${formatIST(p.closed_at)}`}
            </div>
          </li>
        ))}
        {!list.length && <li className="text-[13px] text-slate-400">No approved past incident for this site or type yet.</li>}
      </ul>
    </Card>
  )
}

type CheckResult = {
  files: number; changed: string[]; linked: boolean; single_tag: boolean
  reading: { tag: string; unit: string | null; value: number; ts: string } | null
}

/** Task 51: does the evidence agree with what is stored? */
function EvidenceCheck({ i }: { i: Incident }) {
  const c = (i as Incident & { check?: CheckResult }).check
  if (!c) return null
  const has = (kind: string) => (i.evidence?.some((e) => e.kind === kind) ? 'added' : 'missing')
  const r = c.reading
  return (
    <Card title="Evidence check">
      <ul className="space-y-1.5 text-[13px]">
        <li>
          Alert reading: {r
            ? <>found. {r.tag} was {r.value} {r.unit ?? ''} (saved {formatIST(r.ts)})</>
            : !c.linked ? 'no alert is linked to this incident'
            : !c.single_tag ? 'not checked, the alert is not for a single tag'
            : 'not found in the stored data'}
        </li>
        <li>
          Uploaded files: {!c.files ? 'none'
            : c.changed.length ? <span className="text-red-700">changed since upload: {c.changed.join(', ')}</span>
            : `${c.files} unchanged since upload`}
        </li>
        <li>Photo: {has('photo')}. Field note: {has('note')}. Manual reading: {has('reading')}.</li>
      </ul>
    </Card>
  )
}

/** A stored photo or PDF. Fetched with the sign-in header, then shown from a local object URL. */
function EvidenceFile({ id, name, type, size }: { id: number; name: string; type: string; size: number }) {
  const [url, setUrl] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const image = type.startsWith('image/')
  useEffect(() => {
    if (!image) return
    let u: string | null = null
    incidents.evidenceUrl(id).then((x) => { u = x; setUrl(x) }).catch(() => setUrl(null))
    return () => { if (u) URL.revokeObjectURL(u) }
  }, [id, image])
  const openPdf = async () => {
    const u = await incidents.evidenceUrl(id)
    window.open(u, '_blank', 'noopener')
  }
  if (!image) {
    return (
      <button type="button" onClick={openPdf} className="mt-1 inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2 py-1 text-[12px] text-water-700 hover:bg-slate-50">
        <FileText size={13} />{name} <span className="text-slate-400">{(size / 1024).toFixed(0)} KB</span>
      </button>
    )
  }
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="mt-1.5 block overflow-hidden rounded-lg ring-1 ring-slate-200" title={name}>
        {url ? <img src={url} alt={name} className="h-28 w-auto max-w-[220px] object-cover" /> : <span className="block h-28 w-40 animate-pulse bg-slate-100" />}
      </button>
      {open && url && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/80 p-6" onClick={() => setOpen(false)}>
          <img src={url} alt={name} className="max-h-full max-w-full rounded-lg shadow-2xl" />
          <button type="button" className="absolute right-5 top-5 text-white/80 hover:text-white"><X size={26} /></button>
        </div>
      )}
    </>
  )
}

const WO_STYLE: Record<WorkOrder['status'], string> = {
  open: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  done: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  cancelled: 'bg-slate-100 text-slate-500 ring-slate-500/20',
}

/** Field tasks inside the incident. All must be done or cancelled before the fix can be sent for approval. */
function WorkOrders({ i, busy, run, working }: { i: Incident; busy: boolean; run: (fn: () => Promise<Incident>, reset?: () => void) => Promise<void>; working: boolean }) {
  const me = useMe()
  const { can } = useAuth()
  const { people, nameOf } = usePeople()
  const [task, setTask] = useState('')
  const [who, setWho] = useState('')
  const [due, setDue] = useState('')
  const [equipment, setEquipment] = useState(false)
  const [notes, setNotes] = useState<Record<string, string>>({})
  const list = i.work_orders ?? []
  const engineer = can('incident.assign')
  const owner = (i.assigned_to ?? '').toLowerCase() === me.username.toLowerCase()
  const canAdd = working && (engineer || (owner && can('incident.work')))
  const canFinish = (w: WorkOrder) =>
    engineer || (can('incident.work') && [w.assigned_to ?? '', i.assigned_to ?? ''].some((u) => u.toLowerCase() === me.username.toLowerCase()))
  const open = list.filter((w) => w.status === 'open').length

  return (
    <Card title={`Work orders (${list.length})`} action={open ? <span className="text-[12px] text-amber-600">{open} open</span> : undefined}>
      <ul className="space-y-2.5">
        {list.map((w) => (
          <li key={w.id} className="rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-[13px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[11.5px] text-slate-500">{w.ref}</span>
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${WO_STYLE[w.status]}`}>{w.status}</span>
              <span className="text-[12px] text-slate-500">{w.assigned_to ? `for ${nameOf(w.assigned_to)}` : 'not assigned'}{w.due_at && ` · due ${formatIST(w.due_at)}`}</span>
            </div>
            <div className="mt-1 whitespace-pre-wrap text-ink">{w.task}</div>
            {w.equipment_control && (
              <div className={`mt-1 text-[12px] ${w.approval_status === 'approved' ? 'text-emerald-700' : w.approval_status === 'rejected' ? 'text-red-700' : 'font-medium text-amber-700'}`}>
                Equipment action: {w.approval_status === 'pending' ? (w.status === 'cancelled' ? 'cancelled before a decision' : 'waiting for approval') : <>{w.approval_status} by {nameOf(w.approved_by)} · {formatIST(w.approved_at)}{w.approval_note && <> — {w.approval_note}</>}</>}
              </div>
            )}
            {w.approval_status === 'pending' && w.status === 'open' && working && can('equipment.authorize') && w.created_by.toLowerCase() !== me.username.toLowerCase() && (
              <div className="mt-2 flex gap-2">
                <input value={notes[`a${w.id}`] ?? ''} onChange={(e) => setNotes({ ...notes, [`a${w.id}`]: e.target.value })} placeholder="Note (required to refuse)" className={field} />
                <button type="button" disabled={busy} onClick={() => run(() => incidents.decideEquipment(w.id, true, notes[`a${w.id}`]?.trim() || undefined))}
                  className={`${btn} mt-1 shrink-0 bg-emerald-600 text-white hover:bg-emerald-700`}><ShieldCheck size={14} className="mr-1 inline" />Approve</button>
                <button type="button" disabled={busy || (notes[`a${w.id}`] ?? '').trim().length < 5} onClick={() => run(() => incidents.decideEquipment(w.id, false, notes[`a${w.id}`]?.trim()))}
                  className={`${btn} mt-1 shrink-0 border border-red-200 bg-white text-red-700 hover:bg-red-50`}>Refuse</button>
              </div>
            )}
            {w.done_by && <div className="mt-1 text-[12px] text-slate-500">{w.status === 'done' ? 'Done' : 'Cancelled'} by {nameOf(w.done_by)} · {formatIST(w.done_at)}{w.done_note && <> — {w.done_note}</>}</div>}
            {w.status === 'open' && working && canFinish(w) && (
              <div className="mt-2 flex gap-2">
                <input value={notes[w.id] ?? ''} onChange={(e) => setNotes({ ...notes, [w.id]: e.target.value })} placeholder="What was done / found (required), e.g. Replaced loose cable, reading normal" className={field} />
                <button type="button" disabled={busy || (w.equipment_control && w.approval_status !== 'approved') || (notes[w.id] ?? '').trim().length < 10}
                  title={w.equipment_control && w.approval_status !== 'approved' ? 'Needs approval first' : 'Write what was done first (at least 10 characters)'} onClick={() => run(() => incidents.finishWorkOrder(w.id, 'done', notes[w.id]?.trim() || undefined))}
                  className={`${btn} mt-1 shrink-0 bg-emerald-600 text-white hover:bg-emerald-700`}><ClipboardCheck size={14} className="mr-1 inline" />Done</button>
                {engineer && <button type="button" disabled={busy || (notes[w.id] ?? '').trim().length < 5} title="Write the reason for cancelling first" onClick={() => run(() => incidents.finishWorkOrder(w.id, 'cancelled', notes[w.id]?.trim() || undefined))}
                  className={`${btn} mt-1 shrink-0 border border-slate-200 bg-white text-slate-600 hover:bg-slate-50`}>Cancel</button>}
              </div>
            )}
          </li>
        ))}
        {!list.length && <li className="text-[13px] text-slate-400">No work orders. Add field tasks here, e.g. "Check the flow meter cable at Ekkaluru".</li>}
      </ul>
      {canAdd && (
        <div className="mt-4 grid gap-2 border-t border-slate-100 pt-4 sm:grid-cols-[1fr_auto]">
          <input value={task} onChange={(e) => setTask(e.target.value)} placeholder="Task for the field, e.g. Replace the chlorine probe" className={field} />
          <span />
          <div className="flex flex-wrap gap-2">
            {engineer && (
              <select value={who} onChange={(e) => setWho(e.target.value)} className={`${field} sm:w-52`}>
                <option value="">Who does it…</option>
                {people.filter((p) => p.role !== 'viewer').map((p) => <option key={p.username} value={p.username}>{p.full_name}</option>)}
              </select>
            )}
            <input type="date" value={due} onChange={(e) => setDue(e.target.value)} className={`${field} sm:w-40`} title="Due date (optional)" />
          </div>
          <span className="hidden sm:block" />
          <label className="flex items-center gap-2 text-[12px] text-slate-600">
            <input type="checkbox" checked={equipment} onChange={(e) => setEquipment(e.target.checked)} className="accent-water-600" />
            Operates equipment (pump, valve, dosing, power): needs approval
          </label>
          <button type="button" disabled={busy || task.trim().length < 3}
            onClick={() => run(() => incidents.addWorkOrder(i.ref, {
              task: task.trim(), assigned_to: engineer ? who || undefined : me.username,
              due_at: due ? `${due}T18:00:00+05:30` : undefined, equipment_control: equipment,
            }), () => { setTask(''); setWho(''); setDue(''); setEquipment(false) })}
            className={`${btn} mt-1 bg-navy text-white hover:bg-water-600`}>Add work order</button>
        </div>
      )}
    </Card>
  )
}
