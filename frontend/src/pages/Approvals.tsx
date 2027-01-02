import { useState, type FormEvent } from 'react'
import { api, workflow, type FlowDefinition, type FlowTemplate } from '../api'
import { useAuth, usePeople } from '../auth'
import { Approval, Btn, ErrorLine, Field, Grid, State, inputCls, useAction, words } from '../components/platform'
import { Notifications } from '../components/Notifications'
import { Card, Loading, PageHeader } from '../components/ui'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'

const OWN_SCREEN = ['dpr', 'report_snapshot', 'form_submission', 'rule_change', 'document']

/** Task 1: everything waiting for a decision, and the workflows behind it. */
export function Approvals() {
  const { can } = useAuth()
  const { people } = usePeople()
  const act = useAction()
  const [openOnly, setOpenOnly] = useState(true)
  const [picked, setPicked] = useState<string | null>(null)
  const [f, setF] = useState({ template_code: '', title: '', entity_id: '' })
  const refresh = () => act.run(async () => undefined)
  const items = useLoad(() => workflow.items(openOnly), `${openOnly}-${act.version}`)
  const templates = useLoad(workflow.templates, act.version)
  const startable = (templates.data ?? []).filter((t) => t.status === 'active' && !OWN_SCREEN.includes(t.entity_type))
  const chosen = startable.find((t) => t.code === f.template_code)
  const start = async (e: FormEvent) => {
    e.preventDefault()
    const made = await act.run(() => workflow.start({ template_code: f.template_code, title: f.title, entity_id: f.entity_id.trim() || null }))
    if (made) { setF({ template_code: '', title: '', entity_id: '' }); setPicked(made.ref) }
  }
  return (
    <>
      <PageHeader title="Approvals" subtitle="An engineer sends a DPR. An administrator approves or rejects it" />
      <ErrorLine>{act.error || items.error}</ErrorLine>
      <div className="mb-5 empty:hidden"><Notifications /></div>
      <div className="grid gap-5 xl:grid-cols-[1fr_380px]">
        <div className="min-w-0 space-y-5">
          {can('dpr.send') && <SendDpr onSent={(ref) => { setPicked(ref); refresh() }} />}
          <Card title="Items" action={<label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={!openOnly} onChange={(e) => setOpenOnly(!e.target.checked)} />{tr('Show finished')}</label>}>
            {!items.data ? <Loading /> : (
              <Grid head={['Ref', 'Item', 'State', 'Sent by', 'Updated']} empty={openOnly ? 'Nothing is waiting for approval.' : 'Nothing is finished yet.'}>
                {items.data.filter((i) => i.final !== openOnly).map((i) => (
                  <tr key={i.id} className={picked === i.ref ? 'bg-water-50' : ''}>
                    <td><button type="button" className="whitespace-nowrap font-medium text-water-600 hover:underline" onClick={() => setPicked(i.ref)}>{i.ref}</button></td>
                    <td>{i.title}<div className="text-xs text-slate-500">{i.template_name}{i.assigned_to && ` · ${i.assigned_to}`}</div></td>
                    <td><State value={i.state} label={i.state_label} />{i.overdue && <div className="text-xs text-red-600">{tr('Time limit passed')}</div>}</td>
                    <td>{i.submitted_by}</td><td className="whitespace-nowrap">{formatIST(i.updated_at)}</td>
                  </tr>
                ))}
              </Grid>
            )}
          </Card>
          <details className="space-y-5">
          <summary className="mb-3 cursor-pointer text-sm font-medium text-slate-600">{tr('Complaint closure and workflow settings')}</summary>
          {can('workflow.start') && startable.length > 0 && (
            <Card title="Send a complaint closure for approval">
              <form onSubmit={start} className="grid items-end gap-3 md:grid-cols-2">
                <Field label="Workflow"><select required className={inputCls} value={f.template_code} onChange={(e) => setF({ ...f, template_code: e.target.value })}>
                  <option value="">{tr('Select')}</option>{startable.map((t) => <option key={t.id} value={t.code}>{t.name}</option>)}</select></Field>
                <Field label={chosen?.entity_type === 'complaint' ? 'Complaint reference' : 'File or reference number'}>
                  <input className={inputCls} maxLength={80} required={chosen?.entity_type === 'complaint'} value={f.entity_id} onChange={(e) => setF({ ...f, entity_id: e.target.value })} /></Field>
                <Field label="Title"><input className={inputCls} required minLength={3} maxLength={300} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
                <div><Btn type="submit" disabled={act.busy}>Send</Btn></div>
              </form>
            </Card>
          )}
          <Templates list={templates.data ?? []} manage={can('workflow.manage')} act={act} />
          </details>
        </div>
        <Card title="Decision">
          {picked ? (
            <div className="space-y-4">
              <Approval key={picked} flowRef={picked} onChanged={refresh} />
              {can('workflow.review') && items.data?.some((i) => i.ref === picked && i.entity_type !== 'dpr') && (
                <Field label="Give to"><select className={inputCls} value="" onChange={(e) => e.target.value && act.run(() => workflow.assign(picked, e.target.value))}>
                  <option value="">{tr('Select a person')}</option>{people.map((p) => <option key={p.username} value={p.username}>{p.full_name}</option>)}</select></Field>
              )}
            </div>
          ) : <p className="text-sm text-slate-500">{tr('Open an item to see its history and decide.')}</p>}
        </Card>
      </div>
    </>
  )
}

function SendDpr({ onSent }: { onSent: (ref: string) => void }) {
  const act = useAction()
  const sites = useLoad(api.sites, 'sites')
  const blank = { title: '', purpose: '', cost: '', site_code: '' }
  const [f, setF] = useState(blank)
  const [file, setFile] = useState<File | null>(null)
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    if (!file) return
    const made = await act.run(() => workflow.sendDpr(file, f))
    if (made) { setF(blank); setFile(null); form.reset(); onSent(made.ref) }
  }
  return (
    <Card title="Send a DPR to the administrator">
      <form onSubmit={send} className="grid gap-3 md:grid-cols-2">
        <Field label="Title" className="md:col-span-2"><input className={inputCls} required minLength={3} maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="What is needed and why" className="md:col-span-2"><textarea className={inputCls} rows={3} required minLength={10} maxLength={1000} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} /></Field>
        <Field label="Site (optional)"><select className={inputCls} value={f.site_code} onChange={(e) => setF({ ...f, site_code: e.target.value })}><option value="">{tr('Not for one site')}</option>{sites.data?.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select></Field>
        <Field label="Estimated cost in rupees (optional)"><input className={inputCls} type="number" min={1} step="any" value={f.cost} onChange={(e) => setF({ ...f, cost: e.target.value })} /></Field>
        <Field label="DPR document (PDF, up to 8 MB)"><input type="file" accept="application/pdf" required className="text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
        <div className="flex items-end md:justify-end"><Btn type="submit" disabled={act.busy}>{act.busy ? 'Sending…' : 'Send for approval'}</Btn></div>
      </form>
      <ErrorLine>{act.error}</ErrorLine>
    </Card>
  )
}

function Templates({ list, manage, act }: { list: FlowTemplate[]; manage: boolean; act: ReturnType<typeof useAction> }) {
  const [edit, setEdit] = useState<{ code: string; name: string; entity_type: string; definition: FlowDefinition; isNew: boolean } | null>(null)
  const [text, setText] = useState('')
  const [bad, setBad] = useState('')
  const open = (t: FlowTemplate) => { setEdit({ ...t, isNew: false }); setText(JSON.stringify(t.definition, null, 2)); setBad('') }
  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!edit) return
    let definition: unknown
    try { definition = JSON.parse(text) } catch { setBad('The steps are not valid JSON'); return }
    setBad('')
    if (await act.run(() => workflow.addTemplate({ code: edit.code, name: edit.name, entity_type: edit.entity_type, definition }))) setEdit(null)
  }
  return (
    <Card title="Workflows">
      <Grid head={['Name', 'Steps', 'Status', '']} empty="No workflows yet.">
        {list.map((t) => (
          <tr key={t.id}>
            <td>{t.name}<div className="text-xs text-slate-500">{tr('version')} {t.version}</div></td>
            <td className="text-slate-600">{t.definition.states.map((s) => s.label).join(', ')}</td>
            <td><State value={t.status} /></td>
            <td className="whitespace-nowrap text-right">
              {manage && t.status === 'draft' && <Btn plain disabled={act.busy} onClick={() => act.run(() => workflow.activate(t.id))}>Activate</Btn>}
              {manage && t.status === 'active' && <Btn plain onClick={() => open(t)}>New version</Btn>}
            </td>
          </tr>
        ))}
      </Grid>
      {manage && !edit && <div className="mt-3"><Btn plain onClick={() => { setEdit({ code: '', name: '', entity_type: '', definition: { states: [], transitions: [] }, isNew: true }); setText(JSON.stringify(list[0]?.definition ?? {}, null, 2)) }}>Add workflow</Btn></div>}
      {edit && (
        <form onSubmit={save} className="mt-4 space-y-3 border-t border-slate-100 pt-4">
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Name"><input className={inputCls} required minLength={3} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Code"><input className={inputCls} required disabled={!edit.isNew} pattern="[a-z][a-z0-9_]{2,40}" value={edit.code} onChange={(e) => setEdit({ ...edit, code: e.target.value })} /></Field>
            <Field label="Used for"><input className={inputCls} required disabled={!edit.isNew} pattern="[a-z][a-z0-9_]{2,40}" value={edit.entity_type} onChange={(e) => setEdit({ ...edit, entity_type: e.target.value })} /></Field>
          </div>
          <Field label="Steps (JSON). Items already running keep the version they started with."><textarea className={`${inputCls} font-mono text-xs`} rows={16} spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} /></Field>
          <ErrorLine>{bad}</ErrorLine>
          <div className="flex gap-2"><Btn type="submit" disabled={act.busy}>Save draft</Btn><Btn plain onClick={() => setEdit(null)}>Cancel</Btn></div>
          <p className="text-xs text-slate-500">{tr('A second administrator must activate the draft.')} {edit.isNew ? '' : words(edit.code)}</p>
        </form>
      )}
    </Card>
  )
}
