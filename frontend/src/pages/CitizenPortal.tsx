import { CheckCircle2, Copy, Loader2, LocateFixed, MapPin, RefreshCw, X } from 'lucide-react'
import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { citizen, type ComplaintCategory, type PublicComplaint, type PublicForm } from '../api'
import { getLang, tr } from '../i18n'
import { Shell } from './Login'

// Public pages for citizens: no sign-in. Nothing here reads the staff session or links into the staff app.
const input = 'mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm outline-none transition focus:border-water-400 focus:bg-white focus:ring-2 focus:ring-water-200'
const button = 'flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white shadow transition hover:brightness-110 disabled:opacity-60'
const CATEGORIES: [ComplaintCategory, string][] = [
  ['no_supply', 'No water supply'], ['low_pressure', 'Low pressure'], ['water_quality', 'Dirty or smelly water'],
  ['leakage', 'Pipe or valve leakage'], ['pipe_damage', 'Broken pipeline or tap'], ['overflow', 'Tank overflow'], ['other', 'Other'],
]
const STATUS: Record<string, [string, string]> = {
  new: ['Received', 'bg-slate-100 text-slate-700'], assigned: ['Assigned', 'bg-water-50 text-water-700'],
  in_progress: ['In progress', 'bg-amber-50 text-amber-700'], resolved: ['Resolved', 'bg-emerald-50 text-emerald-700'],
  rejected: ['Not accepted', 'bg-red-50 text-red-700'],
}
const STEP: Record<string, string> = {
  registered: 'Complaint registered', assigned: 'Assigned to our field team', in_progress: 'Work has started',
  update: 'Update from the water department', resolved: 'Resolved', rejected: 'Not accepted',
}
const when = (iso: string) => new Date(iso).toLocaleString(getLang() === 'te' ? 'te-IN' : 'en-IN', {
  day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata',
})

function Page({ title, current, children }: { title: string; current: 'register' | 'track'; children: ReactNode }) {
  const tab = (on: boolean) => `flex-1 rounded-lg px-3 py-2 text-center text-[13px] font-semibold transition ${on ? 'bg-white text-navy shadow-sm' : 'text-slate-500 hover:text-navy'}`
  return (
    <Shell wide note="Your details are used only to resolve your complaint">
      <h1 className="mb-1 text-center text-lg font-semibold text-navy">{tr(title)}</h1>
      <div className="mb-5 mt-3 flex gap-1 rounded-xl bg-slate-100 p-1">
        <a href="/complaint/register" className={tab(current === 'register')}>{tr('Register a Complaint')}</a>
        <a href="/complaint/track" className={tab(current === 'track')}>{tr('Track Complaint')}</a>
      </div>
      {children}
      <a href="/" className="mt-5 block text-center text-[12px] text-slate-500 hover:text-navy">{tr('Staff sign in')}</a>
    </Shell>
  )
}

const Err = ({ children }: { children: ReactNode }) => <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{children}</p>

export function ComplaintRegister() {
  const [cfg, setCfg] = useState<PublicForm | null>(null)
  const [f, setF] = useState({ name: '', mobile: '', village: '', category: '' as ComplaintCategory | '', description: '', consent: false, website: '' })
  const [where, setWhere] = useState<{ lat: number; lon: number } | null>(null)
  const [locating, setLocating] = useState(false)
  const [photos, setPhotos] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState<{ ref: string; warning: string } | null>(null)
  const [copied, setCopied] = useState(false)
  useEffect(() => { citizen.form().then(setCfg).catch(() => setCfg({ enabled: false } as PublicForm)) }, [])
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }))

  function locate() {
    setLocating(true)
    navigator.geolocation?.getCurrentPosition(
      (p) => { setWhere({ lat: +p.coords.latitude.toFixed(5), lon: +p.coords.longitude.toFixed(5) }); setLocating(false) },
      () => { setErr(tr('We could not get your location. You can still send the complaint.')); setLocating(false) },
      { timeout: 10_000, maximumAge: 60_000 })
    if (!navigator.geolocation) setLocating(false)
  }

  function addPhotos(list: FileList | null) {
    const limit = (cfg?.max_photo_mb ?? 5) * 1024 * 1024
    const next = [...photos]
    for (const file of list ?? []) {
      if (!/^image\/(jpeg|png|webp)$/.test(file.type)) { setErr(tr('Only JPG, PNG or WebP photos can be attached.')); continue }
      if (file.size > limit) { setErr(tr('Each photo must be under 5 MB.')); continue }
      if (next.length < (cfg?.max_photos ?? 3)) next.push(file)
    }
    setPhotos(next)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setErr('')
    if (!/^(?:\+?91|0)?[6-9]\d{9}$/.test(f.mobile.replace(/[\s-]/g, ''))) return setErr(tr('Enter a valid 10-digit mobile number.'))
    if (!f.category) return setErr(tr('Choose what the problem is.'))
    if (!f.consent) return setErr(tr('Please agree to the use of your details to continue.'))
    setBusy(true)
    try {
      const r = await citizen.submit({
        name: f.name, mobile: f.mobile, village: f.village, category: f.category, description: f.description, consent: true,
        language: getLang(), form_token: cfg!.token, website: f.website,
        ...(where ? { latitude: where.lat, longitude: where.lon } : {}),
      })
      let lost = 0
      for (const p of photos) await citizen.photo(r.ref, r.upload_token, p).catch(() => { lost++ })
      setDone({ ref: r.ref, warning: lost ? tr('Some photos could not be attached.') : '' })
    } catch (x) {
      setErr(tr((x as Error).message))
      citizen.form().then(setCfg).catch(() => undefined)   // a fresh form token for the next try
    }
    setBusy(false)
  }

  if (done) {
    return (
      <Page title="Complaint registered" current="register">
        <div className="space-y-4 text-center">
          <CheckCircle2 className="mx-auto text-emerald-500" size={40} />
          <p className="text-sm text-slate-600">{tr('Your complaint has been registered. Your reference number is:')}</p>
          <div className="mx-auto flex w-fit items-center gap-2 rounded-xl bg-slate-50 px-5 py-3 ring-1 ring-slate-200">
            <span className="font-mono text-2xl font-bold tracking-widest text-navy" data-notranslate>{done.ref}</span>
            <button type="button" aria-label={tr('Copy')} onClick={() => navigator.clipboard?.writeText(done.ref).then(() => setCopied(true))} className="text-slate-400 hover:text-navy">
              {copied ? <CheckCircle2 size={18} className="text-emerald-500" /> : <Copy size={18} />}
            </button>
          </div>
          <p className="text-xs text-slate-500">{tr('Keep this number. To see the status you will need it and the mobile number you gave.')}</p>
          {done.warning && <Err>{done.warning}</Err>}
          <div className="grid grid-cols-2 gap-2">
            <a href="/complaint/track" className={`${button} !w-auto px-3`}>{tr('Track Complaint')}</a>
            <a href="/complaint/register" className="flex items-center justify-center rounded-lg border border-slate-200 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">{tr('Register another')}</a>
          </div>
        </div>
      </Page>
    )
  }

  return (
    <Page title="Register a Complaint" current="register">
      {cfg && !cfg.enabled ? <Err>{tr('The complaint portal is not available right now. Please try again later.')}</Err> : (
        <form onSubmit={submit} className="space-y-3 text-xs font-medium text-slate-600">
          <div className="grid gap-3 sm:grid-cols-2">
            <label>{tr('Your name')}<input required minLength={2} maxLength={80} value={f.name} onChange={set('name')} autoComplete="name" className={input} /></label>
            <label>{tr('Mobile number')}<input required inputMode="numeric" maxLength={14} value={f.mobile} onChange={set('mobile')} autoComplete="tel" placeholder="98XXXXXXXX" className={input} /></label>
            <label>{tr('Village')}<input required minLength={2} maxLength={80} value={f.village} onChange={set('village')} className={input} /></label>
            <label>{tr('What is the problem?')}
              <select required value={f.category} onChange={set('category')} className={input}>
                <option value="">{tr('Choose…')}</option>
                {CATEGORIES.map(([k, label]) => <option key={k} value={k}>{tr(label)}</option>)}
              </select>
            </label>
          </div>
          <label className="block">{tr('Describe the problem')}
            <textarea required minLength={10} maxLength={1500} rows={4} value={f.description} onChange={set('description')} className={input} />
          </label>
          {/* hidden from people; bots tend to fill every field */}
          <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
            <label>Website<input tabIndex={-1} autoComplete="off" value={f.website} onChange={set('website')} /></label>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {where ? (
              <span className="flex items-center gap-1.5 text-emerald-700"><MapPin size={14} /> {tr('Location added')}
                <button type="button" aria-label={tr('Remove location')} onClick={() => setWhere(null)} className="text-slate-400 hover:text-red-600"><X size={14} /></button></span>
            ) : (
              <button type="button" onClick={locate} disabled={locating} className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 hover:bg-slate-50 disabled:opacity-60">
                {locating ? <Loader2 size={14} className="animate-spin" /> : <LocateFixed size={14} />} {tr('Add my location (optional)')}
              </button>
            )}
            <label className="cursor-pointer rounded-lg border border-slate-200 px-3 py-2 hover:bg-slate-50">
              {tr('Add photos (optional)')}
              <input type="file" accept="image/jpeg,image/png,image/webp" multiple className="sr-only" onChange={(e) => { addPhotos(e.target.files); e.target.value = '' }} />
            </label>
          </div>
          {photos.length > 0 && (
            <ul className="space-y-1">
              {photos.map((p, i) => (
                <li key={`${p.name}-${i}`} className="flex items-center justify-between rounded bg-slate-50 px-2 py-1 font-normal" data-notranslate>
                  <span className="truncate">{p.name}</span>
                  <button type="button" aria-label={tr('Remove photo')} onClick={() => setPhotos(photos.filter((_, j) => j !== i))} className="text-slate-400 hover:text-red-600"><X size={14} /></button>
                </li>
              ))}
            </ul>
          )}
          <label className="flex items-start gap-2 font-normal leading-snug">
            <input type="checkbox" checked={f.consent} onChange={(e) => setF({ ...f, consent: e.target.checked })} className="mt-0.5 accent-water-600" />
            <span>{tr('I agree that the water department may use my name, mobile number and location only to resolve this complaint and to send me updates by text message.')}</span>
          </label>
          {err && <Err>{err}</Err>}
          <button disabled={busy || !cfg} className={button}>{busy && <Loader2 size={16} className="animate-spin" />} {tr('Submit complaint')}</button>
        </form>
      )}
    </Page>
  )
}

export function ComplaintTrack() {
  const [cfg, setCfg] = useState<PublicForm | null>(null)
  const [ref, setRef] = useState(new URLSearchParams(window.location.search).get('ref') ?? '')
  const [mobile, setMobile] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [view, setView] = useState<PublicComplaint | null>(null)
  useEffect(() => { citizen.form().then(setCfg).catch(() => setCfg({ enabled: false } as PublicForm)) }, [])

  // the details stay in this page's memory only; closing the result forgets them
  async function look(e?: FormEvent) {
    e?.preventDefault()
    setBusy(true)
    setErr('')
    try { setView(await citizen.track(ref.trim().toUpperCase(), mobile)) } catch (x) { setErr(tr((x as Error).message)) }
    setBusy(false)
  }

  if (view) {
    const v = view
    const [label, tone] = STATUS[v.status] ?? STATUS.new
    return (
      <Page title="Complaint status" current="track">
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-lg font-bold tracking-widest text-navy" data-notranslate>{v.ref}</span>
            <span className={`rounded-full px-3 py-1 text-xs font-semibold ${tone}`}>{tr(label)}</span>
          </div>
          <dl className="grid gap-2 text-[13px] sm:grid-cols-2">
            <div><dt className="text-slate-400">{tr('Problem')}</dt><dd>{tr(CATEGORIES.find(([k]) => k === v.category)?.[1] ?? 'Other')}</dd></div>
            <div><dt className="text-slate-400">{tr('Village')}</dt><dd data-notranslate>{v.village}</dd></div>
            <div><dt className="text-slate-400">{tr('Registered')}</dt><dd>{when(v.created_at)}</dd></div>
            <div><dt className="text-slate-400">{tr('Photos attached')}</dt><dd>{v.photos}</dd></div>
          </dl>
          <p className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-[13px] text-slate-700" data-notranslate>{v.description}</p>
          <ol className="space-y-3 border-l-2 border-water-200 pl-4">
            {v.events.map((ev, i) => (
              <li key={i}>
                <div className="font-semibold text-navy">{tr(STEP[ev.code] ?? 'Update from the water department')}</div>
                <div className="text-[11px] text-slate-400">{when(ev.at)}</div>
                {ev.note && <p className="mt-0.5 text-[13px] text-slate-600" data-notranslate>{ev.note}</p>}
              </li>
            ))}
          </ol>
          {err && <Err>{err}</Err>}
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => look()} disabled={busy} className="flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">
              <RefreshCw size={14} className={busy ? 'animate-spin' : ''} /> {tr('Refresh')}
            </button>
            <button type="button" onClick={() => { setView(null); setMobile('') }} className="rounded-lg border border-slate-200 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">{tr('Close')}</button>
          </div>
        </div>
      </Page>
    )
  }

  return (
    <Page title="Track Complaint" current="track">
      {cfg && !cfg.enabled ? <Err>{tr('Tracking is not available right now. Please try again later.')}</Err> : (
        <form onSubmit={look} className="space-y-3 text-xs font-medium text-slate-600">
          <label className="block">{tr('Complaint reference number')}
            <input required value={ref} onChange={(e) => setRef(e.target.value.toUpperCase())} maxLength={12} placeholder="CMP-XXXXXXXX" className={`${input} font-mono tracking-wider`} />
          </label>
          <label className="block">{tr('Mobile number used for the complaint')}
            <input required inputMode="numeric" maxLength={14} value={mobile} onChange={(e) => setMobile(e.target.value)} autoComplete="tel" className={input} />
          </label>
          {err && <Err>{err}</Err>}
          <button disabled={busy || !cfg} className={button}>{busy && <Loader2 size={16} className="animate-spin" />} {tr('Show my complaint')}</button>
        </form>
      )}
    </Page>
  )
}
