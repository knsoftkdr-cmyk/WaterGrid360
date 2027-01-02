/** Task 087: laboratory samples on the WTP page. */
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { session } from '../api'
import { useAuth, useMe } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { TestingSchedule, type Due } from './TestingSchedule'
import { Badge, Card, Loading, Notice } from './ui'

type Status = 'collected' | 'in_transit' | 'received' | 'tested' | 'approved' | 'rejected'
type Sample = { id: string; sample_code: string; status: Status; water_type: string; site_name: string; device_name: string | null; collected_by: string; collected_at: string; tested_by: string | null; analyst: string | null; review_note: string | null; retest_of: string | null; retested: boolean; incident_ref: string | null; failed: boolean; seal_number: string | null; holder: string | null; condition: string | null }
type Limit = { parameter: string; name: string; unit: string; min_value: number | null; max_value: number | null; standard: string; approved_by: string | null }
type Options = { sites: { code: string; name: string; scheme: string }[]; devices: { code: string; name: string; site: string }[]; limits: Limit[] }
type Detail = { results: { parameter: string; name: string; value: number; unit: string; method: string; outcome: string }[]; reports: { id: string; filename: string }[]; history: { at: string; actor: string; event: string; note: string | null; from_holder: string | null; to_holder: string | null }[] }

const STATUS: Record<Status, [string, string]> = { collected: ['Collected', 'none'], in_transit: ['In Transit', 'due_soon'], received: ['Received', 'due_soon'], tested: ['Tested', 'due_soon'], approved: ['Approved', 'ok'], rejected: ['Rejected', 'breached'] }
const OUTCOME: Record<string, [string, string]> = { pass: ['Pass', 'ok'], fail: ['Fail', 'breached'], not_assessed: ['Not assessed', 'none'] }
const METHOD: Record<string, string> = { ph: 'Electrometric', turbidity: 'Nephelometric', chlorine: 'DPD colorimetric', tds: 'Gravimetric', hardness: 'EDTA titrimetric', chloride: 'Argentometric titration', fluoride: 'SPADNS colorimetric', nitrate: 'UV spectrophotometric', ecoli: 'Membrane filtration', coliform: 'Membrane filtration' }

const primary = 'min-h-10 rounded-lg bg-navy px-4 text-sm font-medium text-white disabled:opacity-50'
const secondary = 'min-h-10 rounded-lg border border-slate-200 bg-white px-4 text-sm font-medium text-slate-700'
const input = 'min-h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm'

async function request(path: string, body?: unknown): Promise<Response> {
  const res = await fetch(`/api/v1/lab${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${res.status})`)
  }
  return res
}
const getJson = <T,>(path: string): Promise<T> => request(path).then((r) => r.json() as Promise<T>)
const toBase64 = (file: File) => new Promise<string>((done, fail) => {
  const reader = new FileReader()
  reader.onload = () => done(String(reader.result).split(',')[1])
  reader.onerror = () => fail(new Error('The file could not be read'))
  reader.readAsDataURL(file)
})

export function Laboratory() {
  const { can } = useAuth()
  const [version, setVersion] = useState(0)
  const [filter, setFilter] = useState<Status | ''>('')
  const [open, setOpen] = useState('')
  const [params] = useSearchParams() // an incident's "Retest" button arrives with the site and water
  const asked = params.get('site') ? { site: params.get('site')!, water_type: params.get('water') ?? 'treated' } : null
  const [adding, setAdding] = useState(Boolean(asked))
  const [prefill, setPrefill] = useState<Due | null>(asked)
  const [error, setError] = useState('')
  const samples = useLoad(() => getJson<Sample[]>('/samples'), `lab-samples-${version}`, 60_000)
  const options = useLoad(() => getJson<Options>('/options'), `lab-options-${version}`)

  const act = async (path: string, body: unknown) => {
    setError('')
    try {
      await request(path, body)
      setAdding(false)
      setVersion((v) => v + 1)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  if (samples.error || options.error) return <Notice kind="error">{samples.error ?? options.error}</Notice>
  if (!samples.data || !options.data) return <Loading />
  const all = samples.data
  const shown = all.filter((s) => !filter || s.status === filter)
  const waiting = options.data.limits.filter((l) => !l.approved_by)

  return (
    <>
    <TestingSchedule type="laboratory" sites={options.data.sites} canStart={can('lab.collect')} onStart={(due) => { setPrefill(due); setAdding(true) }} />
    <Card title="Water samples" action={can('lab.collect') && <button type="button" className={primary} onClick={() => { setPrefill(null); setAdding(!adding) }}>{adding ? 'Close' : 'New sample'}</button>}>
      <div className="space-y-3">
        {error && <Notice kind="error">{error}</Notice>}
        {adding && can('lab.collect') && <CollectForm key={prefill ? `${prefill.site}-${prefill.water_type}` : 'new'} prefill={prefill} options={options.data} onSave={(body) => act('/samples', body)} />}
        <div className="flex flex-wrap gap-2">
          {(['', ...Object.keys(STATUS)] as (Status | '')[]).map((k) => (
            <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)} className={filter === k ? primary : secondary}>
              {k ? STATUS[k][0] : 'All'} ({k ? all.filter((s) => s.status === k).length : all.length})
            </button>
          ))}
        </div>
        {!shown.length && <p className="text-sm text-slate-500">No samples here yet.</p>}
        <ul className="divide-y divide-slate-100">
          {shown.map((s) => (
            <li key={s.id} className="py-2">
              {s.incident_ref && <Link to={`/incidents/${s.incident_ref}`} className="float-right ml-3 text-sm font-semibold text-red-700 underline">{s.incident_ref}</Link>}
              <button type="button" aria-expanded={open === s.id} onClick={() => setOpen(open === s.id ? '' : s.id)} className="flex w-full flex-wrap items-center gap-3 text-left text-sm">
                <b className="text-ink">{s.sample_code}</b>
                <span className="min-w-40 flex-1 text-slate-600">{s.site_name}{s.device_name && ` · ${s.device_name}`} · {s.water_type} water · {formatIST(s.collected_at)}</span>
                {s.failed && <Badge status="breached" label="Fail" />}
                <Badge status={STATUS[s.status][1]} label={STATUS[s.status][0]} />
              </button>
              {open === s.id && <SampleDetail sample={s} limits={options.data!.limits} version={version} act={act} />}
            </li>
          ))}
        </ul>
        {waiting.length > 0 && can('lab.review') && (
          <details className="text-sm text-slate-600">
            <summary className="cursor-pointer">Limits awaiting approval ({waiting.length})</summary>
            {waiting.map((l) => (
              <div key={l.parameter} className="mt-2 flex items-center gap-3">
                <span className="flex-1">{l.name}: {l.min_value !== null && `min ${l.min_value} `}{l.max_value !== null && `max ${l.max_value} `}{l.unit} ({l.standard})</span>
                <button type="button" className={secondary} onClick={() => { if (window.confirm(`Approve the ${l.name} limit? Check it against the standard first.`)) void act(`/limits/${l.parameter}/approve`, {}) }}>Approve limit</button>
              </div>
            ))}
          </details>
        )}
      </div>
    </Card>
    </>
  )
}

function CollectForm({ options, prefill, onSave }: { options: Options; prefill: Due | null; onSave: (body: unknown) => void }) {
  const [site, setSite] = useState(prefill?.site ?? 'WTP-BALAPPAKONA')
  const [water, setWater] = useState(prefill?.water_type ?? 'treated')
  const [device, setDevice] = useState('')
  const [at, setAt] = useState(() => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16))
  const [note, setNote] = useState('')
  const [seal, setSeal] = useState('')
  const field = (label: string, control: ReactNode) => <label className="text-sm font-medium text-slate-700">{label}{control}</label>
  const known = options.sites.some((s) => s.code === site)
  return (
    <div className="grid gap-3 rounded-lg bg-water-50/50 p-3 sm:grid-cols-2 lg:grid-cols-5">
      {field('Site', <select className={input} value={known ? site : ''} onChange={(e) => { setSite(e.target.value); setDevice('') }}>
        <option value="">Choose…</option>{options.sites.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select>)}
      {field('Water', <select className={input} value={water} onChange={(e) => setWater(e.target.value)}>
        <option value="treated">Treated</option><option value="raw">Raw</option><option value="source">Source</option></select>)}
      {field('Sampling point (optional)', <select className={input} value={device} onChange={(e) => setDevice(e.target.value)}>
        <option value="">Site in general</option>{options.devices.filter((d) => d.site === site).map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}</select>)}
      {field('Collected at', <input type="datetime-local" className={input} value={at} onChange={(e) => setAt(e.target.value)} />)}
      {field('Seal number', <input className={input} value={seal} maxLength={40} onChange={(e) => setSeal(e.target.value)} />)}
      {field('Note (optional)', <input className={input} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />)}
      <button type="button" disabled={!known || !at || seal.trim().length < 3} className={primary}
        onClick={() => onSave({ site, water_type: water, device: device || null, collected_at: new Date(at).toISOString(), note: note.trim() || null, seal_number: seal.trim() })}>Save sample</button>
    </div>
  )
}

function SampleDetail({ sample: s, limits, version, act }: { sample: Sample; limits: Limit[]; version: number; act: (path: string, body: unknown) => Promise<void> }) {
  const me = useMe()
  const { can } = useAuth()
  const [note, setNote] = useState('')
  const data = useLoad(() => getJson<Detail>(`/samples/${s.id}`), `lab-${s.id}-${version}`)
  const d = data.data

  async function download(id: string, name: string) {
    const url = URL.createObjectURL(await (await request(`/reports/${id}`)).blob())
    Object.assign(document.createElement('a'), { href: url, download: name }).click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="mt-2 space-y-3 rounded-lg border border-slate-200 p-3 text-sm text-slate-600">
      {data.error && <Notice kind="error">{data.error}</Notice>}
      <Timeline sample={s} history={d?.history ?? []} />
      <p>Collected by {s.collected_by} · seal {s.seal_number ?? 'not recorded'}{s.holder && ` · now with ${s.holder}`}</p>
      {s.retest_of && <p>Retest or recollection of {s.retest_of}</p>}
      {d && d.results.length > 0 && (
        <table className="w-full"><tbody>
          {d.results.map((r) => (
            <tr key={r.parameter} className="border-b border-slate-100">
              <td className="py-1 font-medium text-ink">{r.name}</td><td>{r.value} {r.unit}</td><td>{r.method}</td>
              <td className="text-right"><Badge status={OUTCOME[r.outcome][1]} label={OUTCOME[r.outcome][0]} /></td>
            </tr>
          ))}
        </tbody></table>
      )}
      {d?.reports.map((r) => <button key={r.id} type="button" className="block underline" onClick={() => void download(r.id, r.filename)}>{r.filename}</button>)}

      {(s.status === 'collected' || s.status === 'in_transit') && can('lab.collect') && <TransferForm sample={s} me={me.full_name} onSave={(body) => act(`/samples/${s.id}/transfer`, body)} />}
      {s.status === 'in_transit' && can('lab.test') && <ReceiptForm sample={s} act={act} />}
      {s.status === 'received' && can('lab.test') && <TestForm limits={limits} analyst={me.full_name} onSave={(body) => act(`/samples/${s.id}/test`, body)} />}
      {s.status === 'tested' && can('lab.review') && s.tested_by?.toLowerCase() !== me.username.toLowerCase() && (
        <div className="flex flex-wrap gap-2">
          <input className={`${input} flex-1`} placeholder="Reason (needed to reject)" value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" className={primary} onClick={() => void act(`/samples/${s.id}/review`, { decision: 'approve', note: note || null })}>Approve</button>
          <button type="button" disabled={!note.trim()} className={`${secondary} text-red-700`} onClick={() => void act(`/samples/${s.id}/review`, { decision: 'reject', note })}>Reject</button>
        </div>
      )}
      {s.status === 'tested' && s.tested_by?.toLowerCase() === me.username.toLowerCase() && <p>Waiting for another officer to review.</p>}
      {s.status === 'rejected' && !s.retested && can('lab.collect') && <RecollectForm sample={s} act={act} />}
      {s.status === 'rejected' && !s.retested && <p className="font-medium text-red-700">Recollection needed{s.review_note && `: ${s.review_note}`}</p>}

      {d && (
        <ol className="text-xs text-slate-500">
          {d.history.map((h, i) => <li key={i}>{formatIST(h.at)} · {h.event} by {h.actor}{h.to_holder && ` · ${h.from_holder ? `${h.from_holder} → ` : 'held by '}${h.to_holder}`}{h.note && `: ${h.note}`}</li>)}
        </ol>
      )}
    </div>
  )
}

function TestForm({ limits, analyst, onSave }: { limits: Limit[]; analyst: string; onSave: (body: unknown) => void }) {
  const [name, setName] = useState(analyst)
  const [values, setValues] = useState<Record<string, string>>({})
  const [methods, setMethods] = useState<Record<string, string>>(METHOD)
  const [file, setFile] = useState<File | null>(null)
  const results = limits.filter((l) => values[l.parameter]?.trim()).map((l) => ({ parameter: l.parameter, value: Number(values[l.parameter]), method: methods[l.parameter] ?? '' }))
  const ready = name.trim().length > 1 && results.length > 0 && results.every((r) => Number.isFinite(r.value) && r.value >= 0 && r.method.trim().length > 1)

  return (
    <div className="space-y-2 rounded-lg bg-water-50/50 p-3">
      <p>Enter only the parameters you tested.</p>
      {limits.map((l) => (
        <div key={l.parameter} className="grid grid-cols-[1fr_8rem_1fr] items-center gap-2">
          <span>{l.name} <span className="text-xs text-slate-400">{l.unit}</span></span>
          <input type="number" min="0" step="any" aria-label={`${l.name} result`} className={input} value={values[l.parameter] ?? ''} onChange={(e) => setValues({ ...values, [l.parameter]: e.target.value })} />
          <input aria-label={`${l.name} method`} className={input} value={methods[l.parameter] ?? ''} onChange={(e) => setMethods({ ...methods, [l.parameter]: e.target.value })} />
        </div>
      ))}
      <label className="block">Analyst<input className={input} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="block">Report (PDF or photo, optional)<input type="file" accept="application/pdf,image/jpeg,image/png" className="block" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
      <button type="button" disabled={!ready} className={primary}
        onClick={async () => onSave({ analyst: name.trim(), results, report_name: file?.name ?? null, report: file ? await toBase64(file) : null })}>Submit results</button>
    </div>
  )
}

const STEPS: [string, string][] = [['collected', 'Collected'], ['dispatched', 'In Transit'], ['received', 'Received'], ['tested', 'Tested'], ['approved', 'Approved']]

function Timeline({ sample: s, history }: { sample: Sample; history: Detail['history'] }) {
  return (
    <ol className="flex flex-wrap items-start gap-x-2 gap-y-1">
      {STEPS.map(([event, label], i) => {
        const h = history.find((x) => x.event === event)
        return (
          <li key={event} className={h ? 'font-medium text-ink' : 'text-slate-400'}>
            {i > 0 && <span className="mr-2 text-slate-300">→</span>}{h ? '● ' : '○ '}{label}
            {h && <span className="block text-[11px] font-normal text-slate-500">{formatIST(h.at)}</span>}
          </li>
        )
      })}
      {s.status === 'rejected' && <li><Badge status="breached" label="Rejected" /></li>}
    </ol>
  )
}

function TransferForm({ sample: s, me, onSave }: { sample: Sample; me: string; onSave: (body: unknown) => void }) {
  const [to, setTo] = useState(s.status === 'collected' ? me : '')
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="flex-1">{s.status === 'collected' ? 'Carried by' : `Hand over from ${s.holder} to`}<input className={input} value={to} maxLength={120} onChange={(e) => setTo(e.target.value)} /></label>
      <button type="button" disabled={to.trim().length < 2} className={primary} onClick={() => onSave({ to_holder: to.trim() })}>{s.status === 'collected' ? 'Dispatch' : 'Record handover'}</button>
    </div>
  )
}

function ReceiptForm({ sample: s, act }: { sample: Sample; act: (path: string, body: unknown) => Promise<void> }) {
  const [seal, setSeal] = useState('')
  const [intact, setIntact] = useState(false)
  const [condition, setCondition] = useState('good')
  const [reason, setReason] = useState('')
  const good = condition === 'good'
  return (
    <div className="space-y-2 rounded-lg bg-water-50/50 p-3">
      <p className="font-medium text-ink">Check on receipt</p>
      <label className="block">Condition<select className={input} value={condition} onChange={(e) => setCondition(e.target.value)}><option value="good">Good</option><option value="damaged">Damaged (including a broken or wrong seal)</option><option value="unsuitable">Unsuitable for testing</option></select></label>
      {good && s.seal_number && (
        <>
          <label className="block">Seal number on the container<input className={input} value={seal} maxLength={40} onChange={(e) => setSeal(e.target.value)} /></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={intact} onChange={(e) => setIntact(e.target.checked)} />Seal is intact</label>
        </>
      )}
      {!good && <label className="block">Reason<input className={input} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></label>}
      {good
        ? <button type="button" disabled={!!s.seal_number && (!intact || !seal.trim())} className={primary} onClick={() => void act(`/samples/${s.id}/receive`, { condition, seal_number: seal.trim() || null, seal_intact: intact })}>Receive</button>
        : <button type="button" disabled={reason.trim().length < 5} className={`${secondary} text-red-700`} onClick={() => void act(`/samples/${s.id}/reject-receipt`, { condition, reason: reason.trim() })}>Reject and request recollection</button>}
    </div>
  )
}

function RecollectForm({ sample: s, act }: { sample: Sample; act: (path: string, body: unknown) => Promise<void> }) {
  const [seal, setSeal] = useState('')
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="flex-1">New seal number<input className={input} value={seal} maxLength={40} onChange={(e) => setSeal(e.target.value)} /></label>
      <button type="button" disabled={seal.trim().length < 3} className={secondary} onClick={() => void act('/samples', { site: '-', water_type: s.water_type, collected_at: new Date().toISOString(), retest_of: s.id, seal_number: seal.trim() })}>Collect replacement sample now</button>
    </div>
  )
}
