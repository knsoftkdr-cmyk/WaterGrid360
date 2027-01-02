/** Task 088: field testing kit results on the WTP page. Works without a signal once the tab has been opened. */
import { useCallback, useEffect, useState, type ChangeEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { HttpError } from '../api'
import { useAuth, useMe, usePeople } from '../auth'
import { ftkDiscard, FTK_EVENT, ftkQueued, ftkRequest, ftkSave, ftkSync, type FtkCapture } from '../ftkQueue'
import { dayInIndia, gpsProblem, supplyProblems, testProblems, TRAINING_MESSAGE, trainingStatus, validKits } from '../ftkValidation'
import { formatIST } from '../hooks'
import { shrink } from './LocationVerification'
import { TestingSchedule, type Due } from './TestingSchedule'
import { Badge, Card, Loading, Notice } from './ui'

type Test = { id: string; test_code: string; status: 'pending' | 'approved' | 'rejected'; water_type: string; site_name: string; kit_code: string; reagent_lot: string; reagent_expiry: string; lat: number; lon: number; accuracy_m: number; captured_at: string; tested_by: string; note: string | null; reviewed_by: string | null; review_note: string | null; flags: string[]; photo_ids: string[]; incident_ref: string | null; results: { name: string; value: number; unit: string; outcome: string }[] }
type Data = { tests: Test[]; sites: { code: string; name: string }[]; parameters: { parameter: string; name: string; unit: string }[]; kits: { code: string; valid_until: string }[]; training: { username: string; trained_on: string; valid_until: string }[] }
type Act = (path: string, body: unknown) => Promise<void>

const STATUS: Record<Test['status'], [string, string]> = { pending: ['Pending review', 'due_soon'], approved: ['Verified', 'ok'], rejected: ['Rejected', 'breached'] }
const OUTCOME: Record<string, [string, string]> = { pass: ['Pass', 'ok'], fail: ['Fail', 'breached'], not_assessed: ['Not assessed', 'none'] }
const primary = 'min-h-11 rounded-lg bg-navy px-4 text-sm font-medium text-white disabled:opacity-50'
const secondary = 'min-h-11 rounded-lg border border-slate-200 bg-white px-4 text-sm font-medium text-slate-700'
const input = 'min-h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm'

export function FieldTesting() {
  const me = useMe()
  const { can } = useAuth()
  const cacheKey = `wg-ftk-${me.username}`
  const [data, setData] = useState<Data | null>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(cacheKey) ?? 'null') as Data | null
      return saved
    } catch { return null }
  })
  const [queue, setQueue] = useState<FtkCapture[]>([])
  const [error, setError] = useState('')
  const [params] = useSearchParams()
  const asked = params.get('site') ? { site: params.get('site')!, water_type: params.get('water') ?? 'treated' } : null
  const [adding, setAdding] = useState(Boolean(asked))
  const [prefill, setPrefill] = useState<Due | null>(asked)
  const [open, setOpen] = useState('')
  const [editing, setEditing] = useState<FtkCapture | null>(null)
  const [filter, setFilter] = useState<Test['status'] | ''>('')

  const load = useCallback(async () => {
    try {
      const next = (await (await ftkRequest('')).json()) as Data
      setData(next)
      setError('')
      // form choices only, so a test can be recorded without a signal
      try { localStorage.setItem(cacheKey, JSON.stringify({ ...next, tests: [] })) } catch { /* storage full */ }
    } catch (e) {
      if (e instanceof HttpError) setError(e.message)
    }
  }, [cacheKey])

  useEffect(() => {
    let count = -1
    const read = () => {
      ftkQueued(me.username).then((q) => {
        setQueue(q)
        if (q.length < count) void load()
        count = q.length
      }).catch(() => undefined)
    }
    read()
    void load()
    window.addEventListener(FTK_EVENT, read)
    window.addEventListener('online', load)
    const timer = setInterval(() => void load(), 60_000) // a reviewer sees new tests without reloading
    return () => { clearInterval(timer); window.removeEventListener(FTK_EVENT, read); window.removeEventListener('online', load) }
  }, [me.username, load])

  const act: Act = async (path, body) => {
    setError('')
    try { await ftkRequest(path, body); await load() } catch (e) { setError((e as Error).message) }
  }

  if (!data) return error ? <Notice kind="error">{error}</Notice> : <Loading />

  const training = trainingStatus(data.training, me.username, dayInIndia())

  return (
    <>
    <TestingSchedule type="field" sites={data.sites} canStart={can('ftk.test') && training === 'valid'} onStart={(due) => { setEditing(null); setPrefill(due); setAdding(true) }} />
    <Card title="Field tests" action={can('ftk.test') && <button type="button" className={primary} disabled={training !== 'valid' && !editing} onClick={() => { setPrefill(null); setEditing(null); setAdding(!adding && !editing) }}>{adding || editing ? 'Close' : 'New test'}</button>}>
      <div className="space-y-3">
        {error && <Notice kind="error">{error}</Notice>}
        {can('ftk.test') && training !== 'valid' && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{TRAINING_MESSAGE[training]}</p>}
        {((adding && training === 'valid') || editing) && <TestForm key={editing?.client_id ?? (prefill ? `${prefill.site}-${prefill.water_type}` : 'new')} prefill={prefill} data={data} initial={editing}
          onSave={async (c) => { await ftkSave(c); setAdding(false); setEditing(null); await ftkSync(me.username); await load() }} />}
        {queue.map((c) => (
          <div key={c.client_id} className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            {c.site_name} · {formatIST(c.captured_at)} · {c.error ?? 'Saved on this phone, waiting to be sent'}
            {c.error && (
              <span className="ml-2">
                <button type="button" className="font-semibold underline" onClick={() => { setAdding(false); setEditing(c) }}>Correct</button>{' '}
                <button type="button" className="underline" onClick={() => void ftkSave({ ...c, error: undefined }).then(() => ftkSync(me.username))}>Retry</button>{' '}
                <button type="button" className="underline" onClick={() => { if (window.confirm('Delete this unsent test?')) void ftkDiscard(c.client_id) }}>Delete</button>
              </span>
            )}
          </div>
        ))}
        <div className="flex flex-wrap gap-2">
          {(['', 'pending', 'approved', 'rejected'] as const).map((k) => (
            <button key={k} type="button" aria-pressed={filter === k} className={filter === k ? primary : secondary} onClick={() => setFilter(k)}>
              {k ? STATUS[k][0] : 'All'} ({data.tests.filter((t) => !k || t.status === k).length})
            </button>
          ))}
        </div>
        {!data.tests.length && !queue.length && <p className="text-sm text-slate-500">No field tests to show.</p>}
        <ul className="divide-y divide-slate-100">
          {data.tests.filter((t) => !filter || t.status === filter).map((t) => (
            <li key={t.id} className="py-2">
              {t.incident_ref && <Link to={`/incidents/${t.incident_ref}`} className="float-right ml-3 text-sm font-semibold text-red-700 underline">{t.incident_ref}</Link>}
              <button type="button" aria-expanded={open === t.id} onClick={() => setOpen(open === t.id ? '' : t.id)} className="flex w-full flex-wrap items-center gap-2 text-left text-sm">
                <b className="text-ink">{t.test_code}</b>
                <span className="min-w-40 flex-1 text-slate-600">{t.site_name} · {t.water_type} water · {formatIST(t.captured_at)}</span>
                {t.results.some((r) => r.outcome === 'fail') && <Badge status="breached" label="Fail" />}
                {t.flags.map((f) => <Badge key={f} status="breached" label={f} />)}
                <Badge status={STATUS[t.status][1]} label={STATUS[t.status][0]} />
              </button>
              {open === t.id && <TestDetail t={t} act={act} />}
            </li>
          ))}
        </ul>
        {can('ftk.review') && <Registers data={data} act={act} />}
      </div>
    </Card>
    </>
  )
}

function TestForm({ data, initial, prefill, onSave }: { data: Data; prefill: Due | null; initial: FtkCapture | null; onSave: (c: FtkCapture) => Promise<void> }) {
  const me = useMe()
  const last = (() => { try { return JSON.parse(localStorage.getItem('wg-ftk-kit') ?? '{}') as Record<string, string> } catch { return {} } })()
  const [site, setSite] = useState(initial?.site ?? prefill?.site ?? '')
  const [water, setWater] = useState(initial?.water_type ?? prefill?.water_type ?? 'treated')
  const [kit, setKit] = useState(initial?.kit_code ?? last.kit ?? '')
  const [lot, setLot] = useState(initial?.reagent_lot ?? last.lot ?? '')
  const [expiry, setExpiry] = useState(initial?.reagent_expiry ?? last.expiry ?? '')
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries((initial?.results ?? []).map((r) => [r.parameter, String(r.value)])))
  const [photos, setPhotos] = useState<string[]>(initial?.photos ?? [])
  const [note, setNote] = useState(initial?.note ?? '')
  // A corrected test keeps where and when it was made, unless that position is the thing the server refused.
  const kept = initial && !gpsProblem(initial.lat, initial.lon, initial.accuracy_m) ? initial : null
  const [fix, setFix] = useState<{ lat: number; lon: number; accuracy: number; at?: string } | null>(
    kept && { lat: kept.lat, lon: kept.lon, accuracy: kept.accuracy_m, at: kept.captured_at })
  const [tried, setTried] = useState(Boolean(initial))
  const [error, setError] = useState('')

  useEffect(() => {
    if (kept) return
    if (!navigator.geolocation) return setError('This browser cannot read GPS. Open the app with https.')
    let best = Infinity
    const watch = navigator.geolocation.watchPosition(
      (p) => { if (p.coords.accuracy < best) { best = p.coords.accuracy; setFix({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy }); setError('') } },
      () => { if (best === Infinity) setError('No GPS position. Allow location and move into the open.') },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 30_000 })
    return () => navigator.geolocation.clearWatch(watch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function add(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? [])
    e.target.value = ''
    try {
      const added = await Promise.all(files.map(shrink))
      setPhotos((p) => [...p, ...added].slice(0, 3))
    } catch { setError('That file is not a usable photo.') }
  }

  const results = data.parameters.filter((p) => values[p.parameter]?.trim()).map((p) => ({ parameter: p.parameter, value: Number(values[p.parameter]) }))
  const gps = fix ? gpsProblem(fix.lat, fix.lon, fix.accuracy) : 'Waiting for a GPS position.'
  const day = dayInIndia(fix?.at ?? Date.now()) // a kept capture is judged on the day it was made
  const kits = validKits(data.kits, day)
  const trained = trainingStatus(data.training, me.username, day)
  const problems = {
    ...testProblems({ site, kit_code: kit, reagent_lot: lot, reagent_expiry: expiry, note, values: Object.values(values) }),
    ...supplyProblems(data.kits, kit, expiry, day),
  }
  const bad = (name: string) => (tried || name === 'reagent_expiry' || name === 'kit_code') && (name !== 'kit_code' || kit) && problems[name] && <span className="block text-red-700">{problems[name]}</span>

  async function save() {
    setTried(true)
    if (gps || trained !== 'valid' || Object.keys(problems).length) return
    try { localStorage.setItem('wg-ftk-kit', JSON.stringify({ kit, lot, expiry })) } catch { /* storage full */ }
    try {
      await onSave({ client_id: initial?.client_id ?? crypto.randomUUID(), username: me.username, site, site_name: data.sites.find((s) => s.code === site)?.name ?? site, water_type: water,
        kit_code: kit.trim(), reagent_lot: lot.trim(), reagent_expiry: expiry, lat: fix!.lat, lon: fix!.lon,
        accuracy_m: fix!.accuracy, captured_at: fix!.at ?? new Date().toISOString(), note: note.trim() || null, results, photos })
    } catch { setError('The test could not be saved on this phone.') }
  }

  return (
    <div className="space-y-3 rounded-lg bg-water-50/50 p-3 text-sm">
      {initial?.error && <p className="text-red-700">Not accepted: {initial.error}</p>}
      <p className={gps ? 'text-amber-700' : 'text-emerald-700'}>{gps ?? `GPS ±${Math.round(fix!.accuracy)} m${kept ? ' (as captured)' : ''}`}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label>Site<select className={input} value={site} onChange={(e) => setSite(e.target.value)}><option value="">Choose…</option>{data.sites.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select>{bad('site')}</label>
        <label>Water<select className={input} value={water} onChange={(e) => setWater(e.target.value)}><option value="treated">Treated</option><option value="raw">Raw</option><option value="source">Source</option></select></label>
        <label>Kit<select className={input} value={kits.some((k) => k.code === kit) ? kit : ''} onChange={(e) => setKit(e.target.value)}>
          <option value="">{kits.length ? 'Choose…' : 'No valid kit registered'}</option>{kits.map((k) => <option key={k.code} value={k.code}>{k.code} (valid until {k.valid_until})</option>)}</select>{bad('kit_code')}</label>
        <label>Reagent lot<input className={input} value={lot} maxLength={60} onChange={(e) => setLot(e.target.value)} />{bad('reagent_lot')}</label>
        <label>Reagent expiry<input type="date" className={input} value={expiry} onChange={(e) => setExpiry(e.target.value)} />{bad('reagent_expiry')}</label>
      </div>
      <p>Enter only what you tested.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {data.parameters.map((p) => (
          <label key={p.parameter} className="flex items-center gap-2"><span className="flex-1">{p.name} <span className="text-xs text-slate-400">{p.unit}</span></span>
            <input type="number" inputMode="decimal" min="0" step="any" className={`${input} !w-28`} value={values[p.parameter] ?? ''} onChange={(e) => setValues({ ...values, [p.parameter]: e.target.value })} /></label>
        ))}
      </div>
      {bad('results')}
      {trained !== 'valid' && <p className="text-red-700">{TRAINING_MESSAGE[trained]}</p>}
      <label className="block">Photos (up to 3)<input type="file" accept="image/*" multiple className="block" onChange={add} /></label>
      <div className="flex gap-2">{photos.map((p, i) => <button key={i} type="button" title="Remove" onClick={() => setPhotos(photos.filter((_, j) => j !== i))}><img src={`data:image/jpeg;base64,${p}`} alt="Attached, tap to remove" className="h-16 w-16 rounded-lg object-cover" /></button>)}</div>
      <input className={input} placeholder="Note (optional)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
      {bad('note')}
      {error && <p className="text-red-700">{error}</p>}
      <button type="button" className={primary} onClick={() => void save()}>{initial ? 'Save and send again' : 'Save test'}</button>
      {tried && gps && <p className="text-red-700">{gps}</p>}
    </div>
  )
}

function TestDetail({ t, act }: { t: Test; act: Act }) {
  const me = useMe()
  const { can } = useAuth()
  const [reason, setReason] = useState('')
  const own = t.tested_by.toLowerCase() === me.username.toLowerCase()

  async function show(id: string) {
    const url = URL.createObjectURL(await (await ftkRequest(`/photos/${id}`)).blob())
    Object.assign(document.createElement('a'), { href: url, download: `${t.test_code}.jpg` }).click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="mt-2 space-y-2 rounded-lg border border-slate-200 p-3 text-sm text-slate-600">
      {t.results.map((r) => <p key={r.name} className="flex items-center justify-between gap-2"><span>{r.name}: <b className="text-ink">{r.value} {r.unit}</b></span><Badge status={OUTCOME[r.outcome][1]} label={OUTCOME[r.outcome][0]} /></p>)}
      <p>Kit {t.kit_code} · lot {t.reagent_lot} · expires {t.reagent_expiry}</p>
      <p>By {t.tested_by} · <a className="underline" target="_blank" rel="noreferrer" href={`https://www.openstreetmap.org/?mlat=${t.lat}&mlon=${t.lon}#map=18/${t.lat}/${t.lon}`}>{t.lat.toFixed(5)}, {t.lon.toFixed(5)}</a> (±{Math.round(t.accuracy_m)} m)</p>
      {t.note && <p data-notranslate>“{t.note}”</p>}
      {t.photo_ids.map((id, i) => <button key={id} type="button" className="mr-3 underline" onClick={() => void show(id)}>Photo {i + 1}</button>)}
      {t.reviewed_by && <p>Reviewed by {t.reviewed_by}{t.review_note && `: ${t.review_note}`}</p>}
      {t.status === 'pending' && can('ftk.review') && !own && (
        <div className="flex flex-wrap gap-2">
          <input className={`${input} flex-1`} placeholder="Reason (needed to reject)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" disabled={t.flags.length > 0} className={primary} onClick={() => void act(`/tests/${t.id}/review`, { decision: 'approve', reason: reason || null })}>Approve</button>
          <button type="button" disabled={!reason.trim()} className={`${secondary} text-red-700`} onClick={() => void act(`/tests/${t.id}/review`, { decision: 'reject', reason })}>Reject</button>
        </div>
      )}
    </div>
  )
}

function Registers({ data, act }: { data: Data; act: Act }) {
  const { people } = usePeople()
  const [kit, setKit] = useState('')
  const [until, setUntil] = useState('')
  const [t, setT] = useState({ username: '', trained_on: '', valid_until: '', reference: '' })
  return (
    <details className="text-sm text-slate-600">
      <summary className="cursor-pointer">Kits and operator training</summary>
      <div className="mt-2 space-y-3">
        {data.kits.map((k) => <p key={k.code}>Kit {k.code}: valid until {k.valid_until}</p>)}
        <div className="flex flex-wrap gap-2">
          <input className={`${input} !w-40`} placeholder="Kit ID" value={kit} onChange={(e) => setKit(e.target.value)} />
          <input type="date" aria-label="Kit valid until" className={`${input} !w-44`} value={until} onChange={(e) => setUntil(e.target.value)} />
          <button type="button" disabled={!kit.trim() || !until} className={secondary} onClick={() => void act('/kits', { code: kit, valid_until: until })}>Save kit</button>
        </div>
        {data.training.map((x, i) => <p key={i}>{x.username}: trained, valid until {x.valid_until}</p>)}
        <div className="flex flex-wrap gap-2">
          <select aria-label="Operator" className={`${input} !w-48`} value={t.username} onChange={(e) => setT({ ...t, username: e.target.value })}><option value="">Operator…</option>{people.map((p) => <option key={p.username} value={p.username}>{p.full_name}</option>)}</select>
          <label>Trained on<input type="date" className={`${input} !w-44`} value={t.trained_on} onChange={(e) => setT({ ...t, trained_on: e.target.value })} /></label>
          <label>Valid until<input type="date" className={`${input} !w-44`} value={t.valid_until} onChange={(e) => setT({ ...t, valid_until: e.target.value })} /></label>
          <input className={`${input} !w-52`} placeholder="Certificate or record no." value={t.reference} onChange={(e) => setT({ ...t, reference: e.target.value })} />
          <button type="button" disabled={!t.username || !t.trained_on || !t.valid_until || t.reference.trim().length < 2} className={secondary} onClick={() => void act('/training', t)}>Save training</button>
        </div>
      </div>
    </details>
  )
}
