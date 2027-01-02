import { useState, type FormEvent } from 'react'
import { api, evidenceFiles, forms, type FormField, type FormTemplate, type NewSubmission } from '../api'
import { useAuth } from '../auth'
import { Approval, Btn, ErrorLine, Field, Grid, State, inputCls, useAction, words } from '../components/platform'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'

const TYPES: Record<FormField['type'], string> = { text: 'Text', number: 'Number', date: 'Date', yes_no: 'Yes or no', choice: 'Choice', photo: 'Photo' }

/** Task 3: build a form, fill it in the field, verify it. */
export function Forms() {
  const { can } = useAuth()
  const act = useAction()
  const list = useLoad(forms.templates, act.version)
  const sent = useLoad(forms.submissions, act.version)
  const [fill, setFill] = useState<FormTemplate | null>(null)
  const [build, setBuild] = useState<FormTemplate | 'new' | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const refresh = () => act.run(async () => undefined)
  return (
    <>
      <PageHeader title="Field forms" subtitle="Surveys and inspections with GPS and photos, verified by a second person">
        {can('forms.manage') && <Btn onClick={() => { setBuild('new'); setFill(null) }}>New form</Btn>}
      </PageHeader>
      <ErrorLine>{act.error || list.error || sent.error}</ErrorLine>
      <div className="space-y-5">
        {build && <Builder key={build === 'new' ? 'new' : build.id} from={build === 'new' ? null : build} onClose={() => setBuild(null)} onSaved={() => { setBuild(null); refresh() }} />}
        {fill && <Fill key={fill.id} form={fill} onClose={() => setFill(null)} onSent={(ref) => { setFill(null); setOpen(ref); refresh() }} />}
        <Card title="Forms">
          {!list.data ? <Loading /> : (
            <Grid head={['Form', 'Questions', 'Status', '']} empty="No forms yet.">
              {list.data.map((t) => (
                <tr key={t.id}>
                  <td>{t.name}<div className="text-xs text-slate-500">{tr('version')} {t.version}{t.gps_required && `, ${tr('GPS needed')}`}</div></td>
                  <td>{t.fields.length}</td><td><State value={t.status} /></td>
                  <td><div className="flex justify-end gap-2">
                    {t.status === 'published' && can('incident.work') && <Btn onClick={() => { setFill(t); setBuild(null) }}>Fill</Btn>}
                    {t.status === 'draft' && can('forms.manage') && <Btn plain disabled={act.busy} onClick={() => act.run(() => forms.publish(t.id))}>Publish</Btn>}
                    {can('forms.manage') && <Btn plain onClick={() => { setBuild(t); setFill(null) }}>New version</Btn>}
                  </div></td>
                </tr>
              ))}
            </Grid>
          )}
        </Card>
        <Card title="Filled forms">
          {!sent.data ? <Loading /> : (
            <Grid head={['Ref', 'Form', 'Place', 'Filled', 'State', '']} empty="No forms have been filled yet.">
              {sent.data.map((s) => (
                <tr key={s.id}><td className="whitespace-nowrap">{s.ref}</td><td>{s.form_name}</td><td>{s.device_name ?? s.site_name ?? '-'}</td><td>{formatIST(s.captured_at)}<div className="text-xs text-slate-500">{s.created_by}</div></td>
                  <td><State value={s.state} /></td><td><Btn plain onClick={() => setOpen(open === s.ref ? null : s.ref)}>Open</Btn></td></tr>
              ))}
            </Grid>
          )}
          {open && <Detail key={open} id={open} onChanged={refresh} />}
        </Card>
      </div>
    </>
  )
}

function Detail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { data, error } = useLoad(() => forms.submission(id), id)
  const act = useAction()
  if (error) return <ErrorLine>{error}</ErrorLine>
  if (!data) return <Loading />
  return (
    <div className="mt-4 grid gap-6 border-t border-slate-100 pt-4 lg:grid-cols-2">
      <dl className="space-y-2 text-sm">
        {data.fields.map((f) => (
          <div key={f.code}><dt className="text-xs text-slate-500">{f.label}</dt><dd>{f.type === 'photo'
            ? data.files.filter((x) => x.field === f.code).map((x) => <button key={x.id} type="button" className="mr-3 text-water-600 hover:underline" onClick={() => act.run(() => evidenceFiles.open('form', x.id, x.filename))}>{x.filename}</button>)
            : f.code in data.answers ? (typeof data.answers[f.code] === 'boolean' ? tr(data.answers[f.code] ? 'Yes' : 'No') : String(data.answers[f.code])) : '-'}</dd></div>
        ))}
        {data.latitude !== null && <div><dt className="text-xs text-slate-500">GPS</dt><dd>{data.latitude.toFixed(6)}, {data.longitude?.toFixed(6)}{data.accuracy_m !== null && ` (± ${Math.round(data.accuracy_m)} m)`}</dd></div>}
        <ErrorLine>{act.error}</ErrorLine>
      </dl>
      <Approval flowRef={data.workflow_ref} onChanged={onChanged} />
    </div>
  )
}

const emptyField = (): FormField => ({ code: '', label: '', type: 'text', required: false })
const codeFrom = (label: string, no: number) => { const c = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^[^a-z]+|_+$/g, '').slice(0, 40); return c.length > 1 ? c : `question_${no}` }

function Builder({ from, onClose, onSaved }: { from: FormTemplate | null; onClose: () => void; onSaved: () => void }) {
  const act = useAction()
  const [f, setF] = useState({ code: from?.code ?? '', name: from?.name ?? '', asset: from?.asset ?? 'site' as FormTemplate['asset'], gps_required: from?.gps_required ?? true })
  const [qs, setQs] = useState<FormField[]>(from?.fields ?? [emptyField()])
  const set = (i: number, change: Partial<FormField>) => setQs(qs.map((q, j) => (j === i ? { ...q, ...change } : q)))
  const save = async (e: FormEvent) => {
    e.preventDefault()
    const fields = qs.map((q, i) => ({ code: q.code || codeFrom(q.label, i + 1), label: q.label.trim(), type: q.type, required: q.required,
      options: q.type === 'choice' ? (q.options ?? []).map((o) => o.trim()).filter(Boolean) : undefined, min: q.type === 'number' ? q.min : undefined, max: q.type === 'number' ? q.max : undefined }))
    if (await act.run(() => forms.add({ ...f, code: f.code || codeFrom(f.name, 1), fields }))) onSaved()
  }
  return (
    <Card title={from ? `${tr('New version')}: ${from.name}` : tr('New form')}>
      <form onSubmit={save} className="space-y-4">
        <div className="grid items-end gap-3 md:grid-cols-3">
          <Field label="Form name"><input className={inputCls} required minLength={3} maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="About"><select className={inputCls} value={f.asset} onChange={(e) => setF({ ...f, asset: e.target.value as FormTemplate['asset'] })}><option value="site">{tr('A site')}</option><option value="device">{tr('A device')}</option><option value="none">{tr('Nothing in particular')}</option></select></Field>
          <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={f.gps_required} onChange={(e) => setF({ ...f, gps_required: e.target.checked })} />{tr('GPS location needed')}</label>
        </div>
        {qs.map((q, i) => (
          <div key={i} className="grid items-end gap-3 border-t border-slate-100 pt-3 md:grid-cols-[1fr_150px_1fr_auto_auto]">
            <Field label={`${tr('Question')} ${i + 1}`}><input className={inputCls} required maxLength={200} value={q.label} onChange={(e) => set(i, { label: e.target.value })} /></Field>
            <Field label="Answer"><select className={inputCls} value={q.type} onChange={(e) => set(i, { type: e.target.value as FormField['type'] })}>{Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{tr(v)}</option>)}</select></Field>
            {q.type === 'choice' ? <Field label="Choices, separated by commas"><input className={inputCls} required value={(q.options ?? []).join(',')} onChange={(e) => set(i, { options: e.target.value.split(',') })} /></Field>
              : q.type === 'number' ? <div className="grid grid-cols-2 gap-2">{(['min', 'max'] as const).map((k) => <Field key={k} label={k === 'min' ? 'Lowest' : 'Highest'}><input className={inputCls} type="number" step="any" value={q[k] ?? ''} onChange={(e) => set(i, { [k]: e.target.value === '' ? undefined : e.target.valueAsNumber })} /></Field>)}</div> : <span />}
            <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={!!q.required} onChange={(e) => set(i, { required: e.target.checked })} />{tr('Needed')}</label>
            <Btn plain disabled={qs.length === 1} onClick={() => setQs(qs.filter((_, j) => j !== i))}>Remove</Btn>
          </div>
        ))}
        <ErrorLine>{act.error}</ErrorLine>
        <div className="flex gap-2"><Btn plain onClick={() => setQs([...qs, emptyField()])}>Add question</Btn><Btn type="submit" disabled={act.busy}>Save draft</Btn><Btn plain onClick={onClose}>Cancel</Btn></div>
      </form>
    </Card>
  )
}

const toBase64 = (file: File) => new Promise<string>((ok, fail) => {
  const r = new FileReader()
  r.onload = () => ok(String(r.result).split(',')[1] ?? '')
  r.onerror = () => fail(new Error('The photo could not be read'))
  r.readAsDataURL(file)
})

function Fill({ form, onClose, onSent }: { form: FormTemplate; onClose: () => void; onSent: (ref: string) => void }) {
  const act = useAction()
  const [clientId] = useState(() => crypto.randomUUID())   // the same id on a second press, so nothing is stored twice
  const places = useLoad<{ code: string; name: string }[]>(async () => (form.asset === 'device' ? api.devices() : form.asset === 'site' ? api.sites() : []), form.id)
  const [place, setPlace] = useState('')
  const [answers, setAnswers] = useState<NewSubmission['answers']>({})
  const [photos, setPhotos] = useState<Record<string, File>>({})
  const [gps, setGps] = useState<GeolocationCoordinates | null>(null)
  const [gpsError, setGpsError] = useState('')
  const put = (code: string, v: string | number | boolean | undefined) => setAnswers((a) => { const n = { ...a }; if (v === undefined || v === '') delete n[code]; else n[code] = v; return n })
  const locate = () => {
    setGpsError('')
    if (!navigator.geolocation) { setGpsError('This browser has no location service'); return }
    navigator.geolocation.getCurrentPosition((p) => setGps(p.coords), () => setGpsError('The location could not be read. Allow location for this site and try again'), { enableHighAccuracy: true, timeout: 20_000 })
  }
  const send = async (e: FormEvent) => {
    e.preventDefault()
    const done = await act.run(async () => forms.submit({
      client_id: clientId, template_id: form.id, answers, site_code: form.asset === 'site' ? place : null, device_code: form.asset === 'device' ? place : null,
      latitude: gps?.latitude ?? null, longitude: gps?.longitude ?? null, accuracy_m: gps?.accuracy ?? null, captured_at: new Date().toISOString(),
      photos: await Promise.all(Object.entries(photos).map(async ([field, file]) => ({ field, filename: file.name, content_type: file.type, data: await toBase64(file) }))),
    }))
    if (done) onSent(done.ref)
  }
  const control = (f: FormField) => {
    const v = answers[f.code]
    if (f.type === 'photo') return <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" required={f.required} className="text-sm" onChange={(e) => { const file = e.target.files?.[0]; setPhotos((p) => { const n = { ...p }; if (file) n[f.code] = file; else delete n[f.code]; return n }) }} />
    if (f.type === 'yes_no') return <select className={inputCls} required={f.required} value={v === undefined ? '' : String(v)} onChange={(e) => put(f.code, e.target.value === '' ? undefined : e.target.value === 'true')}><option value="">{tr('Select')}</option><option value="true">{tr('Yes')}</option><option value="false">{tr('No')}</option></select>
    if (f.type === 'choice') return <select className={inputCls} required={f.required} value={String(v ?? '')} onChange={(e) => put(f.code, e.target.value)}><option value="">{tr('Select')}</option>{f.options?.map((o) => <option key={o}>{o}</option>)}</select>
    if (f.type === 'number') return <input className={inputCls} type="number" step="any" min={f.min} max={f.max} required={f.required} value={v === undefined ? '' : String(v)} onChange={(e) => put(f.code, e.target.value === '' ? undefined : e.target.valueAsNumber)} />
    return <input className={inputCls} type={f.type === 'date' ? 'date' : 'text'} maxLength={4000} required={f.required} value={String(v ?? '')} onChange={(e) => put(f.code, e.target.value)} />
  }
  return (
    <Card title={form.name}>
      <form onSubmit={send} className="max-w-xl space-y-4">
        {form.asset !== 'none' && <Field label={words(form.asset)}><select className={inputCls} required value={place} onChange={(e) => setPlace(e.target.value)}><option value="">{tr('Select')}</option>{places.data?.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</select></Field>}
        {form.fields.map((f) => <Field key={f.code} label={f.required ? `${f.label} *` : f.label}>{control(f)}</Field>)}
        <div className="flex flex-wrap items-center gap-3 text-sm"><Btn plain onClick={locate}>Get GPS location</Btn>{gps ? <span>{gps.latitude.toFixed(6)}, {gps.longitude.toFixed(6)} (± {Math.round(gps.accuracy)} m)</span> : form.gps_required && <span className="text-slate-500">{tr('Needed for this form')}</span>}</div>
        {gpsError && <Notice kind="warn">{tr(gpsError)}</Notice>}
        <ErrorLine>{act.error}</ErrorLine>
        <div className="flex gap-2"><Btn type="submit" disabled={act.busy || (form.gps_required && !gps)}>Send</Btn><Btn plain onClick={onClose}>Cancel</Btn></div>
      </form>
    </Card>
  )
}
