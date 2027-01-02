/** SOP Library tab: documents, their checklist versions, approval and links. */
import { SpareParts } from './SpareParts'
import { useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, FileText, Pencil, Plus, ShieldAlert, Trash2 } from 'lucide-react'
import { formatIST, useLoad } from '../hooks'
import { sopApi, type Library, type Sop, type Task } from '../sopApi'
import { Badge, Card, Loading, Notice } from './ui'

const STATUS: Record<Sop['status'], [string, string]> = { draft: ['Draft', 'none'], submitted: ['Awaiting approval', 'due_soon'], approved: ['Approved', 'ok'], superseded: ['Superseded', 'none'] }
const KIND = { task: 'Task', inspection: 'Inspection', safety: 'Safety' }
const PURPOSE: Record<string, string> = { installation: 'Installation', routine_inspection: 'Routine Inspection', preventive_maintenance: 'Preventive Maintenance', corrective_maintenance: 'Corrective Maintenance', operation: 'Operation', storage_preservation: 'Storage and Preservation', safety_procedures: 'Safety Procedures', complete_manual: 'Complete Manual' }
const purposes = Object.entries(PURPOSE).map(([k, v]) => <option key={k} value={k}>{v}</option>)
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const primary = 'inline-flex items-center gap-1.5 rounded-lg bg-water-400 px-3.5 py-2 text-[13px] font-semibold text-navy disabled:opacity-50'
const secondary = 'inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700 disabled:opacity-40'

export function SopLibrary() {
  const [version, setVersion] = useState(0)
  const [picked, setPicked] = useState<string | null>(null)
  const [adding, setAdding] = useState<{ previous?: Sop } | null>(null)
  const { data, error } = useLoad(sopApi.library, version)
  const reload = () => setVersion((v) => v + 1)
  if (!data) return error ? <Notice kind="error">{error}</Notice> : <Loading />
  return (
    <div className="space-y-4">
      {data.can.manage && !adding && <button type="button" className={primary} onClick={() => setAdding({})}><Plus size={15} />Upload SOP or manual</button>}
      {adding && <Upload lib={data} previous={adding.previous} onClose={() => setAdding(null)} onDone={(id) => { setAdding(null); setPicked(id); reload() }} />}
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full min-w-[600px] text-[13px]">
          <thead className="bg-slate-50 text-left text-xs text-slate-500"><tr>{['Document', 'Equipment', 'Version', 'Effective', 'Status'].map((h) => <th key={h} className="px-4 py-2.5">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">
            {data.sops.map((s) => (
              <tr key={s.id} className={picked === s.id ? 'bg-water-50' : ''}>
                <td className="px-4 py-2.5"><button type="button" className="inline-flex items-center gap-2 text-left font-medium text-water-700 hover:underline" onClick={() => setPicked(s.id)}><FileText size={15} />{s.title}</button></td>
                <td className="px-4 py-2.5">{s.equipment}</td><td className="px-4 py-2.5">v{s.version}</td><td className="px-4 py-2.5">{s.effective_date}</td>
                <td className="px-4 py-2.5"><Badge status={STATUS[s.status][1]} label={STATUS[s.status][0]} /></td>
              </tr>
            ))}
            {!data.sops.length && <tr><td colSpan={5} className="px-4 py-8 text-center text-slate-500">No SOPs yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {picked && <Detail key={picked} id={picked} lib={data} version={version} reload={reload} open={setPicked} newFile={(previous) => setAdding({ previous })} />}
    </div>
  )
}

function Upload({ lib, previous, onClose, onDone }: { lib: Library; previous?: Sop; onClose: () => void; onDone: (id: string) => void }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    const file = (form.elements.namedItem('file') as HTMLInputElement).files![0]
    const fields = Object.fromEntries([...new FormData(form)].filter(([k]) => k !== 'file')) as Record<string, string>
    setError(''); setBusy('Uploading…')
    try {
      const { id } = await sopApi.upload({ ...fields, ...(previous && { previous_id: previous.id }) }, file)
      if (lib.ai) { setBusy('Reading the document…'); await sopApi.send(`/${id}/extract`).catch(() => undefined) } // retry is offered on the SOP
      onDone(id)
    } catch (x) { setError((x as Error).message); setBusy('') }
  }
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-500 sm:grid-cols-2 lg:grid-cols-3">
      <label>Title<input name="title" required minLength={3} defaultValue={previous?.title} className={input} /></label>
      <label>Applicable equipment<input name="equipment" required minLength={2} defaultValue={previous?.equipment} className={input} /></label>
      <label>SOP Purpose<select name="purpose" required defaultValue={previous?.purpose ?? ''} className={input}><option value="" disabled>Choose a purpose</option>{purposes}</select></label>
      <label>Effective date<input type="date" name="effective_date" required className={input} /></label>
      {!previous && <label>Scheme<select name="scheme_id" className={input}>{lib.schemes?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
      <label>PDF (up to 8 MB)<input type="file" name="file" required accept="application/pdf" className={input} /></label>
      {!lib.ai && <p className="col-span-full">AI is not configured, so tasks are added by hand.</p>}
      {error && <div className="col-span-full"><Notice kind="error">{error}</Notice></div>}
      <div className="col-span-full flex gap-2"><button className={primary} disabled={!!busy}>{busy || 'Upload'}</button><button type="button" className={secondary} onClick={onClose}>Cancel</button></div>
    </form>
  )
}

function TaskForm({ task, onSave, onCancel }: { task?: Task; onSave: (body: unknown) => void; onCancel: () => void }) {
  return (
    <form className="grid gap-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-500 sm:grid-cols-6" onSubmit={(e) => {
      e.preventDefault()
      const v = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
      onSave({ kind: v.kind, text: v.text, frequency: v.frequency || null, page: v.page ? Number(v.page) : null })
    }}>
      <label className="sm:col-span-6">Instruction<textarea name="text" required minLength={3} maxLength={1000} rows={2} defaultValue={task?.text} className={input} /></label>
      <label className="sm:col-span-2">Type<select name="kind" defaultValue={task?.kind ?? 'task'} className={input}>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label className="sm:col-span-3">Frequency (as written)<input name="frequency" maxLength={200} defaultValue={task?.frequency ?? ''} className={input} /></label>
      <label>Page<input name="page" type="number" min="1" defaultValue={task?.page ?? ''} className={input} /></label>
      <div className="flex gap-2 sm:col-span-6"><button className={primary}>Save task</button><button type="button" className={secondary} onClick={onCancel}>Cancel</button></div>
    </form>
  )
}

function Detail({ id, lib, version, reload, open, newFile }: { id: string; lib: Library; version: number; reload: () => void; open: (id: string) => void; newFile: (s: Sop) => void }) {
  const { data: s, error: failed } = useLoad(() => sopApi.detail(id), `${id}:${version}`)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [purpose, setPurpose] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [source, setSource] = useState<{ task: string; text: string } | null>(null)
  const [kind, setKind] = useState<'schedule' | 'incident' | 'device'>('schedule')
  const [target, setTarget] = useState('')
  if (!s) return failed ? <Notice kind="error">{failed}</Notice> : <Loading />
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError('')
    try { await fn(); setEditing(null); reload() } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const edit = lib.can.manage && s.status === 'draft'
  const move = (i: number, by: number) => { const ids = s.tasks.map((t) => t.id); [ids[i], ids[i + by]] = [ids[i + by], ids[i]]; void run(() => sopApi.send(`/${id}/order`, 'POST', { ids })) }
  const options = kind === 'schedule' ? lib.schedules : kind === 'incident' ? lib.incidents : lib.devices
  const view = async (t: Task) => {
    try { setSource(source?.task === t.id ? null : { task: t.id, text: (await sopApi.page(id, t.page!)).text }) } catch (e) { setError((e as Error).message) }
  }

  return (
    <Card title={`${s.title} · version ${s.version}`} action={<Badge status={STATUS[s.status][1]} label={STATUS[s.status][0]} />}>
      <div className="space-y-3 text-[13px]">
        <p className="text-slate-500">{PURPOSE[s.purpose]} · {s.equipment} · effective {s.effective_date} · {s.pages} page(s) · prepared by {s.created_by}{s.approved_by && ` · approved by ${s.approved_by}`} ·{' '}
          <button type="button" className="text-water-700 underline" onClick={() => void sopApi.openFile(id)}>{s.filename}</button></p>
        {s.status === 'draft' && s.review_note && <Notice kind="warn">Returned: {s.review_note}</Notice>}
        {s.warnings.map((w) => <Notice key={w} kind="warn">{w}</Notice>)}
        {error && <Notice kind="error">{error}</Notice>}
        {edit && lib.ai && (
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs text-slate-500">SOP Purpose<select className={input} value={purpose || s.purpose} onChange={(e) => setPurpose(e.target.value)}>{purposes}</select></label>
            <button type="button" className={secondary} disabled={busy} onClick={() => {
              if (s.extracted_at && !window.confirm('Replace the extracted tasks with a new extraction? Tasks you added or edited by hand are kept.')) return
              void run(() => sopApi.send(`/${id}/extract`, 'POST', { purpose: purpose || s.purpose, replace: !!s.extracted_at }))
            }}>{busy ? 'Reading the document…' : s.extracted_at ? 'Re-extract checklist' : 'Extract checklist from document'}</button>
          </div>
        )}
        {s.tasks.some((t) => t.review_note) && <Notice kind="warn">{s.tasks.filter((t) => t.review_note).length} task(s) need engineer review.</Notice>}

        <ol className="divide-y divide-slate-100 rounded-lg border border-slate-200">
          {s.tasks.map((t, i) => (
            <li key={t.id} className="px-3 py-2.5">
              {editing === t.id ? <TaskForm task={t} onCancel={() => setEditing(null)} onSave={(b) => void run(() => sopApi.send(`/${id}/tasks/${t.id}`, 'PUT', b))} /> : (
                <div className="flex flex-wrap items-start gap-2">
                  <span className="w-6 text-slate-400">{i + 1}.</span>
                  <div className="min-w-52 flex-1">
                    <p className="text-ink">{t.kind === 'safety' && <ShieldAlert size={14} className="mr-1 inline text-amber-600" />}{t.text}</p>
                    <p className="text-[12px] text-slate-500">{KIND[t.kind]} · {t.frequency ?? 'no frequency stated'} · {t.page ? `page ${t.page}` : 'no page'} · {t.source === 'ai' ? 'extracted' : 'entered by hand'}</p>
                    {t.review_note && <p className="mt-0.5 text-[12px] font-medium text-amber-700">Needs engineer review: {t.review_note}</p>}
                  </div>
                  {t.page && <button type="button" className={secondary} onClick={() => void view(t)}><FileText size={13} />View Source</button>}
                  {edit && <>
                    <button type="button" className={secondary} aria-label="Move up" disabled={busy || i === 0} onClick={() => move(i, -1)}><ArrowUp size={13} /></button>
                    <button type="button" className={secondary} aria-label="Move down" disabled={busy || i === s.tasks.length - 1} onClick={() => move(i, 1)}><ArrowDown size={13} /></button>
                    <button type="button" className={secondary} onClick={() => setEditing(t.id)}><Pencil size={13} />Edit</button>
                    <button type="button" className={`${secondary} text-red-700`} onClick={() => window.confirm('Delete this task?') && void run(() => sopApi.send(`/${id}/tasks/${t.id}`, 'DELETE'))}><Trash2 size={13} />Delete</button>
                  </>}
                </div>
              )}
              {source?.task === t.id && (
                <div className="mt-2 rounded-lg bg-slate-50 p-3 text-[12px]">
                  {t.quote && <p className="mb-2 border-l-4 border-water-400 pl-2 font-medium">“{t.quote}”</p>}
                  <pre className="max-h-56 overflow-auto whitespace-pre-wrap font-sans text-slate-600">{source.text || 'This page has no readable text.'}</pre>
                </div>
              )}
            </li>
          ))}
          {!s.tasks.length && <li className="px-3 py-4 text-center text-slate-500">No tasks yet.</li>}
        </ol>
        {edit && (editing === 'new' ? <TaskForm onCancel={() => setEditing(null)} onSave={(b) => void run(() => sopApi.send(`/${id}/tasks`, 'POST', b))} />
          : <button type="button" className={secondary} onClick={() => setEditing('new')}><Plus size={13} />Add Task</button>)}

        <div className="flex flex-wrap gap-2">
          {edit && <button type="button" className={primary} disabled={busy || !s.tasks.length} onClick={() => (!s.tasks.some((t) => t.review_note) || window.confirm('Some tasks are still flagged for review. Submit anyway?')) && void run(() => sopApi.send(`/${id}/submit`))}>Submit for approval</button>}
          {lib.can.approve && s.status === 'submitted' && <>
            <button type="button" className={primary} disabled={busy} onClick={() => void run(() => sopApi.send(`/${id}/decision/approve`))}>Approve</button>
            <button type="button" className={secondary} disabled={busy} onClick={() => { const note = window.prompt('What needs correcting?'); if (note) void run(() => sopApi.send(`/${id}/decision/return`, 'POST', { note })) }}>Return</button>
          </>}
          {lib.can.manage && s.status === 'approved' && <>
            <button type="button" className={secondary} onClick={() => void sopApi.send(`/${id}/revise`).then((r) => { reload(); open(r.id!) }, (e: Error) => setError(e.message))}>Edit checklist (new version)</button>
            <button type="button" className={secondary} onClick={() => newFile(s)}>Upload new document version</button>
          </>}
        </div>

        {(s.status === 'approved' || s.links.length > 0) && (
          <div className="border-t border-slate-100 pt-3">
            <p className="mb-1 font-semibold">Linked to</p>
            {s.links.map((l) => <p key={l.id}>{l.label} {lib.can.manage && s.status === 'approved' && <button type="button" className="text-red-700 underline" onClick={() => void run(() => sopApi.send(`/${id}/links/${l.id}`, 'DELETE'))}>Remove</button>}</p>)}
            {!s.links.length && <p className="text-slate-500">Not linked yet.</p>}
            {lib.can.manage && s.status === 'approved' && (
              <div className="mt-2 flex flex-wrap gap-2">
                <select aria-label="Link type" className="rounded-lg border border-slate-200 px-2 py-1.5" value={kind} onChange={(e) => { setKind(e.target.value as typeof kind); setTarget('') }}><option value="schedule">Maintenance schedule</option><option value="incident">Work order</option><option value="device">Equipment</option></select>
                <select aria-label="Record" className="max-w-xs rounded-lg border border-slate-200 px-2 py-1.5" value={target} onChange={(e) => setTarget(e.target.value)}><option value="">Choose</option>{options?.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select>
                <button type="button" className={secondary} disabled={!target} onClick={() => void run(() => sopApi.send(`/${id}/links`, 'POST', { kind, target }))}>Link</button>
              </div>
            )}
          </div>
        )}
        {s.status === 'approved' && <SpareParts title="Parts named in this checklist" query={`sop=${id}`} />}
        <details className="text-slate-500"><summary className="cursor-pointer">History</summary>{s.history.map((h, i) => <p key={i}>{formatIST(h.at)} · {h.actor} · {h.action.replace('sop.', '')}</p>)}</details>
      </div>
    </Card>
  )
}
