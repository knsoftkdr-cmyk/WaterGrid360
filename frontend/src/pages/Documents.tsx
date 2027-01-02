import { Fragment, useState, type FormEvent } from 'react'
import { documents, evidenceFiles, type DocDetail, type DocField } from '../api'
import { useAuth } from '../auth'
import { Approval, Btn, ErrorLine, Field, Grid, State, inputCls, useAction, words } from '../components/platform'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'

const STATES: Record<string, string> = { draft: 'Not checked yet', confirmed: 'Checked and confirmed', rejected: 'Rejected' }
const VALUE: Record<string, [string, string]> = { proposed: ['draft', 'Check this'], confirmed: ['confirmed', 'Correct'], corrected: ['corrected', 'Corrected'], rejected: ['wrong', 'Wrong'] }
const KINDS = { order: 'Order', dpr: 'DPR', inspection_report: 'Inspection report', other: 'Other' }

/** Task 10: values from a PDF, each with its page and quote, confirmed by an officer. */
export function Documents() {
  const { can } = useAuth()
  const act = useAction()
  const { data, error } = useLoad(documents.list, act.version)
  const [open, setOpen] = useState<string | null>(null)
  const [f, setF] = useState({ kind: 'order', title: '' })
  const [file, setFile] = useState<File | null>(null)
  const add = async (e: FormEvent) => {
    e.preventDefault()
    if (!file) return
    const made = await act.run(() => documents.add(file, f.kind, f.title))
    if (made) { setOpen(made.ref); setF({ ...f, title: '' }) }
  }
  return (
    <>
      <PageHeader title="Documents" subtitle="Pick the important details out of a long PDF, such as the order number, date and deadline" />
      <ErrorLine>{act.error || error}</ErrorLine>
      <div className="space-y-5">
        {can('workflow.start') && (
          <Card title="Add a document">
            <form onSubmit={add} className="grid items-end gap-3 md:grid-cols-[180px_1fr_1fr_auto]">
              <Field label="What is it?"><select className={inputCls} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{tr(v)}</option>)}</select></Field>
              <Field label="Title"><input className={inputCls} required minLength={3} maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
              <Field label="PDF, up to 8 MB"><input type="file" accept="application/pdf" required className="text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
              <Btn type="submit" disabled={act.busy}>Upload</Btn>
            </form>
          </Card>
        )}
        <Card title="Uploaded documents">
          {!data ? !error && <Loading /> : (
            <Grid head={['Ref', 'Title', 'Pages', 'Added', 'State', '']} empty="No documents yet. Upload a PDF to begin.">
              {data.map((d) => (
                <Fragment key={d.id}><tr><td className="whitespace-nowrap">{d.ref}</td><td>{d.title}<div className="text-xs text-slate-500">{tr(KINDS[d.kind as keyof typeof KINDS] ?? d.kind)}</div></td><td>{d.page_count}</td><td>{formatIST(d.created_at)}<div className="text-xs text-slate-500">{d.created_by}</div></td>
                  <td><State value={d.state} label={tr(STATES[d.state] ?? words(d.state))} /></td><td><Btn plain onClick={() => setOpen(open === d.ref ? null : d.ref)}>{open === d.ref ? 'Close' : 'Open'}</Btn></td></tr>
                {open === d.ref && <tr><td colSpan={6}><Review id={d.ref} onChanged={() => act.run(async () => undefined)} /></td></tr>}</Fragment>
              ))}
            </Grid>
          )}
        </Card>
      </div>
    </>
  )
}

function Review({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { can } = useAuth()
  const act = useAction()
  const { data, error } = useLoad(() => documents.one(id), `${id}-${act.version}`)
  const [page, setPage] = useState(1)
  if (error) return <ErrorLine>{error}</ErrorLine>
  if (!data) return <Loading />
  const locked = !!data.finished_at
  const left = data.fields.filter((f) => f.status === 'proposed').length
  const scanned = data.pages.some((p) => !p.trim())
  return (
    <Card title={`${data.ref} ${data.title}`} action={<Btn plain onClick={() => act.run(() => evidenceFiles.open('document', data.ref, data.filename))}>Download PDF</Btn>}>
      <div className="grid gap-6 xl:grid-cols-2">
        <div className="min-w-0 space-y-3">
          {!locked && can('workflow.start') && !data.fields.some((f) => f.source === 'ai') && (
            <div className="space-y-2"><Btn disabled={act.busy} onClick={() => act.run(() => documents.extract(id))}>{act.busy ? 'Working…' : 'Read with AI'}</Btn>
              <p className="text-xs text-slate-500">{tr('This sends the document to the AI service (Google Gemini). Do not use it for confidential documents.')}</p></div>
          )}
          {scanned && <Notice kind="warn">{tr('Some pages are scans without text, so quotes on them cannot be checked automatically. Compare them with the PDF.')}</Notice>}
          <ErrorLine>{act.error}</ErrorLine>
          <h3 className="text-sm font-semibold">{tr('Details found')}{!locked && left > 0 && <span className="ml-2 text-xs font-medium text-amber-700">{left} {tr('left to check')}</span>}</h3>
          {data.fields.length === 0 && <p className="text-sm text-slate-500">{tr('No details yet.')}</p>}
          {data.fields.map((f) => <Value key={f.id} f={f} busy={act.busy} editable={!locked && can('workflow.review')} onPage={() => setPage(f.page)} decide={(s, v) => act.run(() => documents.decide(id, f.id, s, v))} />)}
          {!locked && can('workflow.start') && <AddValue doc={data} page={page} busy={act.busy} add={(b) => act.run(() => documents.addField(id, b))} />}
          <div className="border-t border-slate-100 pt-4"><h3 className="mb-2 text-sm font-semibold">{tr('Finish')}</h3>
            {!locked && <p className="mb-2 text-xs text-slate-500">{tr('Confirm works only after every detail is checked.')}</p>}<Approval key={act.version} flowRef={data.workflow_ref} onChanged={() => { act.run(async () => undefined); onChanged() }} /></div>
        </div>
        <div className="min-w-0">
          <h3 className="mb-2 text-sm font-semibold">{tr('Text of the PDF')}</h3>
          <div className="mb-2 flex items-center gap-2 text-sm"><Btn plain disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Btn><span>{tr('Page')} {page} / {data.pages.length}</span><Btn plain disabled={page >= data.pages.length} onClick={() => setPage(page + 1)}>Next</Btn></div>
          <pre className="max-h-[640px] overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-4 font-sans text-sm leading-relaxed text-slate-700">{data.pages[page - 1] || tr('This page is a scan without text. Open the PDF to read it.')}</pre>
        </div>
      </div>
    </Card>
  )
}

function Value({ f, busy, editable, onPage, decide }: { f: DocField; busy: boolean; editable: boolean; onPage: () => void; decide: (status: string, value?: string) => void }) {
  const [v, setV] = useState(f.final_value ?? f.value)
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <div className="flex items-center justify-between gap-2"><b className="font-semibold">{words(f.name)}</b><State value={VALUE[f.status][0]} label={tr(VALUE[f.status][1])} /></div>
      {editable ? <input className={inputCls} aria-label={words(f.name)} value={v} onChange={(e) => setV(e.target.value)} /> : <div>{f.final_value ?? f.value}</div>}
      <button type="button" onClick={onPage} className="block text-left text-xs text-water-600 hover:underline">{tr('Page')} {f.page}: “{f.quote}”</button>
      {f.quote_found === false && <p className="text-xs font-medium text-red-600">{tr('This quote is not on that page. Check it carefully.')}</p>}
      {f.quote_found === null && <p className="text-xs text-amber-700">{tr('Scanned page: the quote was not checked.')}</p>}
      {editable && <div className="flex gap-2"><Btn disabled={busy || !v.trim()} onClick={() => (v.trim() === f.value ? decide('confirmed') : decide('corrected', v))}>{v.trim() === f.value ? 'Correct' : 'Save correction'}</Btn><Btn plain disabled={busy} onClick={() => decide('rejected')}>Wrong</Btn></div>}
    </div>
  )
}

function AddValue({ doc, page, busy, add }: { doc: DocDetail; page: number; busy: boolean; add: (b: { name: string; value: string; page: number; quote: string }) => Promise<unknown> }) {
  const [f, setF] = useState({ name: '', value: '', quote: '' })
  return (
    <form aria-label={tr('Add a detail yourself')} className="grid items-end gap-3 border-t border-slate-100 pt-4 md:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); if (await add({ ...f, page })) setF({ name: '', value: '', quote: '' }) }}>
      <h3 className="text-sm font-semibold md:col-span-2">{tr('Add a detail yourself')}</h3>
      <Field label="Which detail?"><select required className={inputCls} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })}><option value="">{tr('Select')}</option>{doc.names.map((n) => <option key={n} value={n}>{words(n)}</option>)}</select></Field>
      <Field label="What does the PDF say?"><input required className={inputCls} maxLength={2000} value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} /></Field>
      <Field label={`${tr('Copy the exact words from page')} ${page}`}><input required className={inputCls} maxLength={500} value={f.quote} onChange={(e) => setF({ ...f, quote: e.target.value })} /></Field>
      <div><Btn plain type="submit" disabled={busy}>Add detail</Btn></div>
    </form>
  )
}
