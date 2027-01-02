/** The "Source risk" tab of the Sites page: the source list and one source. Classification happens in the backend. */
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { sourceRisk, type RiskLevel, type RiskRule, type SourceDetail, type SourceOptions } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { Badge, Card, Loading, Notice, PageHeader } from './ui'
import { SeasonalAssessments } from './SeasonalAssessments'
import { automationApi, seasonalApi, type CalendarEntry, type SeasonalOverview, type Workspace } from '../seasonalApi'
import { AddForm, Field, More, Select, State, STATUS, input, link, primary, today, useAction } from './sourceForms'

const RISK: Record<RiskLevel, [string, string]> = { high: ['High', 'breached'], medium: ['Medium', 'due_soon'], low: ['Low', 'ok'], insufficient: ['Insufficient Data', 'none'] }
const TYPES: Record<string, string> = { river: 'River', reservoir: 'Reservoir', canal: 'Canal', borewell: 'Borewell', open_well: 'Open well', infiltration_well: 'Infiltration well', summer_storage_tank: 'Summer storage tank', intake: 'Intake', other: 'Other' }
const OPS: [string, string][] = [['lt', '<'], ['lte', '≤'], ['gt', '>'], ['gte', '≥']]

const Risk = ({ level }: { level: RiskLevel }) => <Badge status={RISK[level][1]} label={RISK[level][0]} />
export function SourceRisk() {
  const [params, setParams] = useSearchParams()
  const [version, setVersion] = useState(0)
  const reload = () => setVersion((v) => v + 1)
  const list = useLoad(sourceRisk.list, version)
  const options = useLoad(sourceRisk.options)
  const { can } = useAuth()
  const [f, setF] = useState({ q: '', risk: '', type: '', status: '' })
  const id = params.get('source')
  const open = (source?: string) => setParams(source ? { tab: 'risk', source } : { tab: 'risk' })
  const view = params.get('view') ?? 'overview'

  if (id) return <><button type="button" className={`${link} mb-3`} onClick={() => { open(); reload() }}>← All sources</button><Detail key={id} id={id} factors={options.data?.factors ?? {}} view={view} setView={(v) => setParams({ tab: 'risk', source: id, view: v })} /></>

  const rows = (list.data ?? []).filter((r) => (!f.q || `${r.name} ${r.location}`.toLowerCase().includes(f.q.toLowerCase()))
    && (!f.risk || r.risk_level === f.risk) && (!f.type || r.source_type === f.type) && (!f.status || r.status === f.status))
  const filter = (key: 'risk' | 'type' | 'status', all: string, items: [string, string][]) => (
    <div className="w-44"><Select required={false} value={f[key]} onChange={(v) => setF({ ...f, [key]: v })} options={[['', all], ...items]} /></div>
  )

  return (
    <>
      <PageHeader title="Source risk" subtitle="Choose a source. Results are prepared automatically from verified records and approved rules." />
      <div className="mb-4 flex flex-wrap gap-2">
        <input className={`${input} !w-64`} placeholder="Search name or location" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        {filter('risk', 'All risk levels', Object.entries(RISK).map(([k, v]) => [k, v[0]]))}
        {filter('type', 'All source types', Object.entries(TYPES))}
        {filter('status', 'All approval statuses', ['not_assessed', 'pending', 'approved'].map((s) => [s, STATUS[s]]))}
      </div>
      {list.loading && !list.data && <Loading />}
      {list.error && <Notice kind="error">{list.error}</Notice>}
      {list.data && (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>{['Source', 'Type', 'Risk', 'Reason', 'Approval', 'Next action'].map((h) => <th key={h} className="px-4 py-3 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r) => (
                <tr key={r.id} className="align-top hover:bg-slate-50">
                  <td className="px-4 py-2.5"><button type="button" className={`${link} text-left`} onClick={() => open(r.id)}>{r.name}</button>{r.priority && <span className="ml-2"><Badge status="off" label={r.priority} /></span>}</td>
                  <td className="px-4 py-2.5 text-slate-500">{TYPES[r.source_type]}</td>
                  <td className="whitespace-nowrap px-4 py-2.5"><Risk level={r.risk_level} /></td>
                  <td className="max-w-xs px-4 py-2.5">{r.reasons[0]}{r.reasons.length > 1 && <span className="text-slate-400"> +{r.reasons.length - 1} more</span>}</td>
                  <td className="whitespace-nowrap px-4 py-2.5"><State s={r.status} /></td>
                  <td className="px-4 py-2.5">{r.next_action ?? <span className="text-slate-400">Nothing pending</span>}</td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={6} className="px-4 py-6 text-center text-slate-500">{list.data.length ? 'No sources match these filters.' : 'No water sources registered yet.'}</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-4 space-y-3">
        {can('source.assess') && options.data && <NewSource options={options.data} done={reload} />}
        {options.data && <More title="Settings: risk rules and seasonal calendar"><Rules options={options.data} /><Calendar options={options.data} /></More>}
      </div>
    </>
  )
}

function NewSource({ options, done }: { options: SourceOptions; done: () => void }) {
  const [scheme, setScheme] = useState(options.schemes[0]?.id ?? '')
  const [site, setSite] = useState('')
  const name = options.sites.find((s) => s.id === site)?.name ?? ''
  return (
    <div>
      <AddForm label="Add water source" done={done} save={(v) => sourceRisk.post('', { ...v, scheme_id: scheme, site_id: site || null })}>
        {options.schemes.length > 1 && <Field label="Scheme"><Select value={scheme} onChange={(v) => { setScheme(v); setSite('') }} options={options.schemes.map((s) => [s.id, s.name])} /></Field>}
        <Field label="Registered site (fills the name and location)"><Select value={site} onChange={setSite} required={false} options={[['', 'Not a registered site'], ...options.sites.filter((s) => s.scheme_id === scheme).map((s): [string, string] => [s.id, s.name])]} /></Field>
        <Field label="Source name"><input key={`n${site}`} name="name" defaultValue={name} required minLength={2} className={input} /></Field>
        <Field label="Source type"><Select name="source_type" options={Object.entries(TYPES)} /></Field>
        <Field label="Location (village, mandal or landmark)"><input key={`l${site}`} name="location" defaultValue={name} required minLength={2} className={input} /></Field>
      </AddForm>
    </div>
  )
}

const TABS = [['overview', 'Overview'], ['risk', 'Risk assessment'], ['seasonal', 'Seasonal assessment']] as const
const when = (ts: string) => new Date(ts).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' })

function Detail({ id, factors, view, setView }: { id: string; factors: Record<string, string>; view: string; setView: (v: string) => void }) {
  const [version, setVersion] = useState(0)
  const done = () => setVersion((v) => v + 1)
  const { can } = useAuth()
  // bring the schedule, readings and result up to date on opening; viewers only read
  const load = useLoad(async () => {
    if (version === 0 && can('source.assess')) await automationApi.refresh(id).catch(() => undefined)
    const [s, w, seasonal] = await Promise.all([sourceRisk.detail(id), automationApi.workspace(id), seasonalApi.overview(id)])
    return { s, w, seasonal }
  }, version)
  if (!load.data) return load.error ? <Notice kind="error">{load.error}</Notice> : <Loading />
  const { s, w, seasonal } = load.data
  const latest = s.assessments.find((a) => a.id === w.current_assessment_id) ?? s.assessments.find((a) => a.status !== 'rejected')
  const level = w.evaluation.level === 'insufficient' ? 'insufficient' : (latest?.risk_level ?? w.evaluation.level)

  return (
    <div className="space-y-4">
      <PageHeader title={s.name} subtitle={`${TYPES[s.source_type]}, ${s.location}${s.priority ? `. Priority ${s.priority} (${s.priority_ref})` : ''}`}>
        <div className="flex items-center gap-2"><Risk level={level} />{w.current_assessment_id && latest && <State s={latest.status} />}</div>
      </PageHeader>
      {load.error && <Notice kind="error">{load.error}</Notice>}
      <div role="tablist" className="flex gap-4 border-b border-slate-200 text-sm font-semibold">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={view === key} onClick={() => setView(key)}
            className={`-mb-px border-b-2 px-1 pb-2 ${view === key ? 'border-water-500 text-ink' : 'border-transparent text-slate-400 hover:text-ink'}`}>{label}</button>
        ))}
      </div>
      {view === 'overview' && <Overview id={id} s={s} w={w} seasonal={seasonal} done={done} setView={setView} />}
      {view === 'risk' && <RiskTab id={id} s={s} w={w} factors={factors} done={done} setView={setView} />}
      {view === 'seasonal' && <SeasonalAssessments id={id} data={seasonal} sensor={w.sensor} done={done} />}
    </div>
  )
}

type TabProps = { id: string; s: SourceDetail; w: Workspace; done: () => void; setView: (v: string) => void }

function Overview({ id, s, w, seasonal, done, setView }: TabProps & { seasonal: SeasonalOverview }) {
  const { can } = useAuth()
  const review = seasonal.assessments.filter((a) => a.status === 'submitted').length
  const record = seasonal.assessments.filter((a) => (a.status === 'scheduled' || a.status === 'rejected') && a.state !== 'upcoming').length
  const pending = s.assessments.some((a) => a.id === w.current_assessment_id && a.status === 'pending')
  const actions: [string, string][] = [
    ...(pending ? [['Approve or reject the risk result', 'risk'] as [string, string]] : []),
    ...(review ? [[`Review ${review} seasonal reading(s)`, 'seasonal'] as [string, string]] : []),
    ...(record ? [[`${record} seasonal reading(s) still to be recorded`, 'seasonal'] as [string, string]] : []),
    ...w.evaluation.missing.map((m): [string, string] => [m.text, m.key === 'seasonal' ? 'seasonal' : 'risk']),
  ]
  return (
    <>
      <Card title="Next actions">
        {actions.length ? <ul className="space-y-1 text-sm">{actions.map(([text, tab]) => <li key={text}><button type="button" className={`${link} text-left`} onClick={() => setView(tab)}>{text}</button></li>)}</ul>
          : <p className="text-sm text-slate-500">Nothing is waiting for this source.</p>}
      </Card>
      <Card title="Level sensor"><Sensor id={id} w={w} done={done} /></Card>
      {can('source.approve') && <More title="Advanced: official priority">
        <AddForm label="Set official priority" done={done} save={(v) => sourceRisk.setPriority(id, { priority: v.priority || null, reference: v.reference || null })}>
          <Field label="Priority"><Select name="priority" required={false} options={[['', 'None'], ...[1, 2, 3, 4, 5].map((n): [string, string] => [`P${n}`, `P${n}`])]} /></Field>
          <Field label="Official order reference"><input name="reference" className={input} /></Field>
        </AddForm>
      </More>}
    </>
  )
}

/** One-time confirmation of the suggested sensor; after that its readings are used automatically. */
function Sensor({ id, w, done }: { id: string; w: Workspace; done: () => void }) {
  const { can } = useAuth()
  const [change, setChange] = useState(false)
  const [tag, setTag] = useState(w.suggested_sensors[0]?.id ?? '')
  const [basis, setBasis] = useState('')
  const { run, busy, error } = useAction(() => { setChange(false); done() })
  const { latest, months } = w.history
  const chosen = w.suggested_sensors.find((x) => x.id === tag)

  if (w.sensor && !change) return (
    <div className="space-y-2 text-sm">
      <p><b>{w.sensor.label}</b> <span className="text-slate-500">measures {w.sensor.basis === 'depth' ? 'depth to water' : 'water height'}, confirmed by {w.sensor.mapped_by}</span></p>
      <p>{latest ? <>Latest reading <b>{latest.value} {w.sensor.unit}</b> on {when(latest.ts)}</> : 'No reliable readings received from this sensor yet.'}</p>
      {months.length > 0 && <details><summary className="cursor-pointer text-slate-600">Monthly history</summary>
        <table className="mt-2 w-full max-w-lg"><thead className="text-left text-xs text-slate-500"><tr>{['Month', `Lowest (${w.sensor.unit})`, `Highest (${w.sensor.unit})`, 'Readings'].map((h) => <th key={h} className="py-1 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">{months.map((m) => <tr key={m.month}><td className="py-1">{m.month}</td><td>{m.low}</td><td>{m.high}</td><td>{m.readings}</td></tr>)}</tbody></table>
      </details>}
      {can('source.approve') && <button type="button" className={link} onClick={() => setChange(true)}>Change sensor</button>}
    </div>
  )
  if (!chosen) return <p className="text-sm text-slate-500">No suitable level sensor is registered for this source, so seasonal levels are entered by hand.</p>
  return (
    <div className="space-y-3 text-sm">
      <p className="text-slate-500">Suggested sensor. {chosen.why.join('. ')}.</p>
      {error && <Notice kind="error">{error}</Notice>}
      {can('source.approve') ? <div className="flex flex-wrap items-end gap-3">
        <div className="w-96 max-w-full"><Field label="Sensor"><Select value={tag} onChange={setTag} options={w.suggested_sensors.map((x) => [x.id, `${x.label} (${x.unit})`])} /></Field></div>
        <div className="w-64"><Field label="What it measures"><Select value={basis} onChange={setBasis} options={[['', 'Choose'], ['height', 'Water height'], ['depth', 'Depth to water']]} /></Field></div>
        <button type="button" className={primary} disabled={busy || !basis} onClick={() => run(() => seasonalApi.mapSensor(id, { tag_id: tag, basis }))}>Confirm sensor</button>
        {w.sensor && <button type="button" className={link} onClick={() => setChange(false)}>Cancel</button>}
      </div> : <p>{chosen.label}. An engineer or administrator needs to confirm it.</p>}
    </div>
  )
}

function RiskTab({ id, s, w, factors, done, setView }: TabProps & { factors: Record<string, string> }) {
  const { can, user } = useAuth()
  const { run, busy, error } = useAction(done)
  const [rejecting, setRejecting] = useState(false)
  const [note, setNote] = useState('')
  const e = w.evaluation
  const current = s.assessments.find((a) => a.id === w.current_assessment_id)
  const entered = (current?.evidence as { entered_by?: string[] } | undefined)?.entered_by ?? []
  const mayDecide = can('source.approve') && user?.username !== current?.assessed_by
  const missing = new Set(e.missing.map((m) => m.key))
  const inspectionForm = <AddForm label="Add inspection" done={done} save={(v, form) => sourceRisk.inspect(id, Object.fromEntries(Object.entries(v).filter(([k]) => k !== 'file')), (form.elements.namedItem('file') as HTMLInputElement).files![0])}>
    <Field label="Inspected on"><input type="date" name="inspected_on" required max={today()} className={input} /></Field>
    <Field label="Inspector"><input name="inspector" required minLength={2} className={input} /></Field>
    <Field label="Observed condition"><Select name="condition" options={[['adequate', 'Adequate'], ['reduced', 'Reduced'], ['critical', 'Critical'], ['dry', 'Dry']]} /></Field>
    <Field label="Observations"><input name="observations" required minLength={3} className={input} /></Field>
    <Field label="Photo or PDF report (max 8 MB)"><input type="file" name="file" required accept="image/jpeg,image/png,image/webp,application/pdf" className={input} /></Field>
  </AddForm>
  const requirementForm = <AddForm label={w.source.required_mld ? 'Change daily requirement' : 'Enter daily requirement'} done={done} save={(v) => automationApi.requirement(id, { required_mld: Number(v.mld), reference: v.reference })}>
    <Field label="Daily requirement (MLD)"><input type="number" step="any" min="0" name="mld" required defaultValue={w.source.required_mld ?? ''} className={input} /></Field>
    <Field label="Record it comes from"><input name="reference" required minLength={3} defaultValue={w.source.required_ref ?? ''} className={input} /></Field>
  </AddForm>
  const checkShortages = <button type="button" className={link} disabled={busy} onClick={() => run(() => automationApi.checkShortages(id))}>I have checked: the shortage records are complete up to today</button>
  const pendingInspections = s.inspections.filter((i) => i.status === 'pending')

  return (
    <>
      {error && <Notice kind="error">{error}</Notice>}
      <Card title="Result">
        <div className="space-y-3 text-sm">
          <div className="flex items-center gap-2"><Risk level={e.level} />
            {current ? <State s={current.status} /> : <span className="text-slate-500">{e.level === 'insufficient' ? 'No result can be given yet' : 'Result not yet prepared'}</span>}</div>
          <ul className="list-disc pl-5">{e.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          {current?.status === 'approved' && <p className="text-slate-500">Approved by {current.decided_by}.</p>}
          {current?.status === 'rejected' && <p className="text-slate-500">Rejected by {current.decided_by}: {current.decision_note}. A new result is prepared when the records change.</p>}
          {!current && e.level !== 'insufficient' && can('source.assess') && <button type="button" className={primary} disabled={busy} onClick={() => run(() => automationApi.refresh(id))}>Prepare for approval</button>}
          {current?.status === 'pending' && (mayDecide && !entered.includes(user?.username ?? '') ? (
            <div className="flex flex-wrap items-end gap-3">
              {!rejecting && <button type="button" className={primary} disabled={busy} onClick={() => run(() => sourceRisk.post(`/assessments/${current.id}/decision`, { approve: true }))}>Approve result</button>}
              {rejecting && <div className="w-96 max-w-full"><Field label="Why is it rejected?"><input className={input} value={note} onChange={(ev) => setNote(ev.target.value)} autoFocus /></Field></div>}
              {rejecting && <button type="button" className={primary} disabled={busy || note.trim().length < 3} onClick={() => run(() => sourceRisk.post(`/assessments/${current.id}/decision`, { approve: false, note }))}>Confirm rejection</button>}
              <button type="button" className={link} onClick={() => setRejecting(!rejecting)}>{rejecting ? 'Cancel' : 'Reject'}</button>
            </div>
          ) : <p className="text-slate-500">Waiting for approval by an authorised officer who did not enter the figures.</p>)}
        </div>
      </Card>

      {(e.missing.length > 0 || pendingInspections.length > 0) && <Card title="Needed from you">
        <div className="space-y-3 text-sm">
          {e.missing.map((m) => (
            <div key={m.key}><p className="font-medium">{m.text}</p>
              {m.key === 'inspection' && can('source.assess') && inspectionForm}
              {m.key === 'requirement' && can('source.assess') && requirementForm}
              {m.key === 'shortages' && can('source.assess') && checkShortages}
              {m.key === 'seasonal' && <button type="button" className={link} onClick={() => setView('seasonal')}>Open seasonal assessment</button>}
              {m.key === 'rules' && <p className="text-slate-500">Rules are under Settings on the source list.</p>}
            </div>
          ))}
          {pendingInspections.map((i) => (
            <div key={i.id} className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-2">
              <span>Inspection {i.inspected_on} by {i.inspector}: {i.condition}. {i.observations}</span>
              <button type="button" className={link} onClick={() => run(() => sourceRisk.file(i.id, i.filename))}>Evidence file</button>
              {can('source.approve') && user?.username !== i.recorded_by ? [true, false].map((ok) => <button key={String(ok)} type="button" className={link} disabled={busy} onClick={() => run(() => sourceRisk.post(`/inspections/${i.id}/decision`, { approve: ok }))}>{ok ? 'Verify' : 'Reject'}</button>) : <State s={i.status} />}
            </div>
          ))}
        </div>
      </Card>}

      {w.incidents.length > 0 && can('source.assess') && <Card title="Confirmed supply incidents at this site">
        <p className="mb-2 text-sm text-slate-500">Add an incident only if this source caused the shortage.</p>
        {w.incidents.map((i) => (
          <div key={i.id} className="border-t border-slate-100 py-2 text-sm"><p>{i.ref}: {i.title}. Confirmed cause: {i.confirmed_cause}</p>
            <AddForm label="Add as source shortage" done={done} save={(v) => automationApi.fromIncident(id, { incident_id: i.id, started_on: v.started_on, ended_on: v.ended_on || null })}>
              <Field label="Shortage started"><input type="date" name="started_on" required defaultValue={i.started_on} max={today()} className={input} /></Field>
              <Field label="Shortage ended"><input type="date" name="ended_on" defaultValue={i.ended_on} max={today()} className={input} /></Field>
            </AddForm>
          </div>
        ))}
      </Card>}

      <More title="Evidence used">
        <table className="w-full max-w-xl"><tbody className="divide-y divide-slate-100">
          {Object.entries(factors).map(([k, label]) => <tr key={k}><td className="py-1.5 text-slate-500">{label}</td><td className="py-1.5 text-right font-medium">{e.factors[k] ?? 'Missing'}</td></tr>)}
        </tbody></table>
        <p>Rules: {e.evidence.rule_set ?? 'none approved'}</p>
        <p>Inspection: {e.evidence.inspection ?? 'none verified and in date'}</p>
        <p>Seasonal results: {e.evidence.seasonal ?? 'no verified pair with availability'}</p>
        <p>Shortages: {e.evidence.shortages.join('; ') || 'none recorded'}</p>
      </More>

      <More title="History and manual records">
        {s.assessments.map((a) => <p key={a.id} className="flex flex-wrap items-center gap-2"><span>{a.assessed_on}</span><Risk level={a.risk_level} /><State s={a.status} /><span className="text-slate-500">prepared by {a.assessed_by}{a.decided_by && `, decided by ${a.decided_by}`}{a.decision_note && `: ${a.decision_note}`}</span>
          {/* results typed in by a person keep the earlier approval route */}
          {a.status === 'pending' && a.id !== w.current_assessment_id && can('source.approve') && user?.username !== a.assessed_by && a.assessed_by !== 'WaterGrid (automatic)' && <button type="button" className={link} onClick={() => run(() => sourceRisk.post(`/assessments/${a.id}/decision`, { approve: true }))}>Approve</button>}</p>)}
        {s.inspections.map((i) => <p key={i.id} className="flex flex-wrap items-center gap-2"><span>Inspection {i.inspected_on}, {i.condition}</span><State s={i.status} /><button type="button" className={link} onClick={() => run(() => sourceRisk.file(i.id, i.filename))}>Evidence file</button></p>)}
        {s.shortage_records.map((h) => <p key={h.id}>Shortage {h.started_on} to {h.ended_on ?? 'ongoing'}: {h.details} ({h.reference})</p>)}
        {can('source.assess') && <>
          {!missing.has('inspection') && <div>{inspectionForm}</div>}
          {!missing.has('requirement') && <div>{requirementForm}</div>}
          <div><AddForm label="Add shortage" done={done} save={(v) => sourceRisk.post(`/${id}/shortages`, { ...v, ended_on: v.ended_on || null })}>
            <Field label="Started on"><input type="date" name="started_on" required max={today()} className={input} /></Field>
            <Field label="Ended on (blank if ongoing)"><input type="date" name="ended_on" max={today()} className={input} /></Field>
            <Field label="What happened"><input name="details" required minLength={3} className={input} /></Field>
            <Field label="Register or letter reference"><input name="reference" required minLength={3} className={input} /></Field>
          </AddForm></div>
          {!missing.has('shortages') && <div>{checkShortages}</div>}
        </>}
      </More>
    </>
  )
}

/** The approved DSS rule set, and (with permission) entry of a new one. Nothing is pre-filled. */
function Rules({ options }: { options: SourceOptions }) {
  const [version, setVersion] = useState(0)
  const done = () => setVersion((v) => v + 1)
  const sets = useLoad(sourceRisk.rules, version)
  const { can, user } = useAuth()
  const { run, error } = useAction(done)
  const blank: RiskRule = { level: 'high', factor: 'availability_pct', op: 'lt', value: '' }
  const [rules, setRules] = useState<RiskRule[]>([blank, { ...blank, level: 'medium' }, { ...blank, level: 'low' }])
  const change = (i: number, patch: Partial<RiskRule>) => setRules(rules.map((r, n) => (n === i ? { ...r, ...patch } : r)))
  const describe = (r: RiskRule) => `${RISK[r.level][0]}: ${options.factors[r.factor]} ${OPS.find(([k]) => k === r.op)?.[1] ?? 'is'} ${r.value}`

  return (
    <Card title="DSS risk rules">
      {sets.data && !sets.data.some((r) => r.status === 'approved') && <Notice kind="warn">No approved rule set. Every new assessment will show Insufficient Data.</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {sets.data?.filter((r) => r.status !== 'retired').map((set) => (
        <details key={set.id} className="border-b border-slate-100 py-2 text-sm">
          <summary className="cursor-pointer font-medium">{set.title} ({set.approval_reference}) <State s={set.status} /></summary>
          <p className="mt-1 text-slate-500">Inspection valid {set.inspection_valid_days} days · shortages counted over {set.shortage_lookback_years} years</p>
          <ul className="list-disc pl-5">{set.rules.map((r, i) => <li key={i}>{describe(r)}</li>)}</ul>
          {set.status === 'draft' && can('source.approve') && user?.username !== set.created_by && <button type="button" className={link} onClick={() => run(() => sourceRisk.post(`/rules/${set.id}/approve`))}>Approve rule set</button>}
        </details>
      ))}
      {can('source.rules') && <div className="pt-2"><AddForm label="Enter rule set" done={done} save={(v) => sourceRisk.post('/rules', {
        ...v, scheme_id: v.scheme_id ?? options.schemes[0]?.id, inspection_valid_days: Number(v.inspection_valid_days), shortage_lookback_years: Number(v.shortage_lookback_years),
        rules: rules.map((r) => ({ ...r, value: r.factor === 'field_condition' ? r.value : Number(r.value) })),
      })}>
        {options.schemes.length > 1 && <Field label="Scheme"><Select name="scheme_id" options={options.schemes.map((s) => [s.id, s.name])} /></Field>}
        <Field label="Title"><input name="title" required minLength={3} className={input} /></Field>
        <Field label="Government order or approval reference"><input name="approval_reference" required minLength={3} className={input} /></Field>
        <Field label="Inspection valid for (days)"><input type="number" min="1" name="inspection_valid_days" required className={input} /></Field>
        <Field label="Count shortages over (years)"><input type="number" min="1" max="50" name="shortage_lookback_years" required className={input} /></Field>
        <p className="col-span-full text-xs text-slate-500">Copy the values from the approved document. High and Medium apply if any of their rules match; Low only if all Low rules match.</p>
        {rules.map((r, i) => {
          const field = r.factor === 'field_condition'
          return (
            <div key={i} className="col-span-full flex flex-wrap gap-2">
              <div className="w-28"><Select value={r.level} onChange={(v) => change(i, { level: v as RiskRule['level'] })} options={[['high', 'High'], ['medium', 'Medium'], ['low', 'Low']]} /></div>
              <div className="w-80"><Select value={r.factor} onChange={(v) => change(i, { factor: v, op: v === 'field_condition' ? 'eq' : 'lt', value: v === 'field_condition' ? 'adequate' : '' })} options={Object.entries(options.factors)} /></div>
              <div className="w-20"><Select value={r.op} onChange={(v) => change(i, { op: v })} options={field ? [['eq', 'is']] : OPS} /></div>
              <div className="w-32">{field
                ? <Select value={String(r.value)} onChange={(v) => change(i, { value: v })} options={options.conditions.map((c) => [c, c])} />
                : <input type="number" step="any" required value={r.value} onChange={(e) => change(i, { value: e.target.value })} className={input} />}</div>
              {rules.length > 3 && <button type="button" className={link} onClick={() => setRules(rules.filter((_, n) => n !== i))}>Remove</button>}
            </div>
          )
        })}
        <button type="button" className={`${link} col-span-full text-left`} onClick={() => setRules([...rules, blank])}>+ Another rule</button>
      </AddForm></div>}
    </Card>
  )
}

const SEASONS: [string, string][] = [['pre_monsoon', 'Pre-monsoon'], ['post_monsoon', 'Post-monsoon']]

/** The approved seasonal calendar. Assessments are scheduled from it every year. */
function Calendar({ options }: { options: SourceOptions }) {
  const [version, setVersion] = useState(0)
  const done = () => setVersion((v) => v + 1)
  const entries = useLoad(automationApi.calendar, version)
  const { can, user } = useAuth()
  const { run, error } = useAction(done)
  const day = (m: number, d: number) => new Date(2001, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
  return (
    <Card title="Seasonal calendar">
      {error && <Notice kind="error">{error}</Notice>}
      {entries.data && !entries.data.some((c) => c.status === 'approved') && <Notice kind="warn">No approved calendar, so nothing is scheduled automatically.</Notice>}
      {entries.data?.map((c: CalendarEntry) => (
        <p key={c.id} className="flex flex-wrap items-center gap-2 border-b border-slate-100 py-2 text-sm">
          <span className="font-medium">{SEASONS.find(([k]) => k === c.season)?.[1]}</span>
          <span>{day(c.start_month, c.start_day)} to {day(c.end_month, c.end_day)}, due {c.due_days} days later ({c.approval_reference})</span><State s={c.status} />
          {c.status === 'draft' && can('source.approve') && user?.username !== c.created_by && <button type="button" className={link} onClick={() => run(() => automationApi.approveCalendar(c.id))}>Approve</button>}
        </p>
      ))}
      {can('source.rules') && <div className="pt-2"><AddForm label="Enter calendar dates" done={done} save={(v) => {
        const [, sm, sd] = v.start.split('-').map(Number)
        const [, em, ed] = v.end.split('-').map(Number)
        return automationApi.addCalendar({ scheme_id: v.scheme_id ?? options.schemes[0]?.id, season: v.season, start_month: sm, start_day: sd, end_month: em, end_day: ed, due_days: Number(v.due_days), approval_reference: v.approval_reference })
      }}>
        {options.schemes.length > 1 && <Field label="Scheme"><Select name="scheme_id" options={options.schemes.map((s) => [s.id, s.name])} /></Field>}
        <Field label="Season"><Select name="season" options={SEASONS} /></Field>
        <Field label="Window starts (year is ignored)"><input type="date" name="start" required className={input} /></Field>
        <Field label="Window ends (year is ignored)"><input type="date" name="end" required className={input} /></Field>
        <Field label="Due this many days after the window"><input type="number" name="due_days" min="0" max="90" required className={input} /></Field>
        <Field label="Approval reference"><input name="approval_reference" required minLength={3} className={input} /></Field>
      </AddForm></div>}
    </Card>
  )
}
