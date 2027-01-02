import { Camera, Crosshair, ImagePlus, Loader2, MapPin, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { location, type LocationRecord, type LocationStatus } from '../api'
import { useAuth, useMe } from '../auth'
import { ftkSync } from '../ftkQueue'
import { formatIST, useLoad } from '../hooks'
import { discard, enqueue, queued, QUEUE_EVENT, SENT_EVENT, sync, type QueuedCapture } from '../locationQueue'
import { Badge, Card, Notice } from './ui'

export const VERIFICATION: Record<LocationStatus, { label: string; tone: string; color: string }> = {
  not_verified: { label: 'Not Verified', tone: 'none', color: '#64748B' },
  pending: { label: 'Pending', tone: 'due_soon', color: '#B45309' },
  verified: { label: 'Verified', tone: 'ok', color: '#047857' },
  rejected: { label: 'Rejected', tone: 'offline', color: '#B91C1C' },
}

const MAX_PHOTOS = 3
const GOOD_M = 10 // stop listening once the fix is this good
const WARN_M = 30
const MAX_M = 500 // the server refuses anything worse
const LISTEN_MS = 30_000

type Fix = { lat: number; lon: number; accuracy_m: number; captured_at: string }
type Draft = { fix: Fix | null; photos: string[]; note: string }

// kept outside the component: the page is re-mounted when new data arrives, and a capture in progress must survive that
const drafts = new Map<string, Draft>()

const primary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white hover:bg-navy/90 disabled:opacity-50'
const secondary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50'

const inScheme = (f: Fix) => f.lat >= 13.5 && f.lat <= 16.5 && f.lon >= 76.5 && f.lon <= 79.5
const mapUrl = (lat: number, lon: number) => `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=18/${lat}/${lon}`

/** Metres between two points (haversine). */
function distance(a: [number, number], b: [number, number]) {
  const r = Math.PI / 180
  const h = Math.sin(((b[0] - a[0]) * r) / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(((b[1] - a[1]) * r) / 2) ** 2
  return 2 * 6371000 * Math.asin(Math.sqrt(h))
}
const metres = (m: number) => (m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`)

/** A camera photo shrunk to a JPEG of at most 1600 px, as base64 without the data: prefix. */
export async function shrink(file: File): Promise<string> {
  const url = URL.createObjectURL(file)
  try {
    const img = new Image()
    img.src = url
    await img.decode()
    const scale = Math.min(1, 1600 / Math.max(img.width, img.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(img.width * scale)
    canvas.height = Math.round(img.height * scale)
    canvas.getContext('2d')!.drawImage(img, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL('image/jpeg', 0.8).split(',')[1]
  } finally {
    URL.revokeObjectURL(url)
  }
}

export function useQueue() {
  const me = useMe()
  const [items, setItems] = useState<QueuedCapture[]>([])
  useEffect(() => {
    const read = () => { queued(me.username).then(setItems).catch(() => setItems([])) }
    read()
    window.addEventListener(QUEUE_EVENT, read)
    return () => window.removeEventListener(QUEUE_EVENT, read)
  }, [me.username])
  return items
}

/** Mounted once in the layout: sends waiting captures on start, on reconnect and every half minute. */
export function LocationSync() {
  const me = useMe()
  const items = useQueue()
  useEffect(() => {
    const go = () => { if (document.visibilityState === 'visible') { void sync(me.username); void ftkSync(me.username) } }
    go()
    window.addEventListener('online', go)
    document.addEventListener('visibilitychange', go)
    const timer = setInterval(go, 30_000)
    return () => {
      window.removeEventListener('online', go)
      document.removeEventListener('visibilitychange', go)
      clearInterval(timer)
    }
  }, [me.username])
  if (!items.length) return null
  return (
    <div className="border-b border-amber-200 bg-amber-50 px-5 py-2 text-[13px] text-amber-800" role="status">
      <span>Location captures saved on this phone, not yet sent:</span>{' '}
      {items.map((c) => (
        <Link key={c.client_id} to={`/sites/${c.site_code}`} className="mr-3 font-medium underline">{c.site_name}</Link>
      ))}
    </div>
  )
}

export function LocationVerification({ code, name }: { code: string; name: string }) {
  const me = useMe()
  const { can } = useAuth()
  const draftKey = `${me.username}:${code}`
  const [params, setParams] = useSearchParams()
  const [version, setVersion] = useState(0)
  const data = useLoad(() => location.overview(code), `${code}-${version}`)
  const waiting = useQueue().filter((c) => c.site_code === code)
  const [draft, setDraftState] = useState<Draft | null>(() => drafts.get(draftKey) ?? null)
  const [message, setMessage] = useState('')
  const [history, setHistory] = useState(false)
  const card = useRef<HTMLDivElement>(null)

  const setDraft = useCallback((next: Draft | null | ((d: Draft | null) => Draft | null)) => {
    const value = typeof next === 'function' ? next(drafts.get(draftKey) ?? null) : next
    if (value) drafts.set(draftKey, value)
    else drafts.delete(draftKey)
    setDraftState(value)
  }, [draftKey])

  const start = useCallback(() => { setMessage(''); setDraft({ fix: null, photos: [], note: '' }) }, [setDraft])

  // "Verify Location" on the map opens this page with ?verify=1
  useEffect(() => {
    if (params.get('verify') !== '1') return
    if (can('location.capture') && !drafts.has(draftKey)) start()
    card.current?.scrollIntoView({ block: 'start' })
    setParams({}, { replace: true })
  }, [params, setParams, can, draftKey, start])

  useEffect(() => {
    const sent = (e: Event) => {
      if ((e as CustomEvent).detail !== code) return
      setMessage('Sent for review.')
      setVersion((v) => v + 1)
    }
    window.addEventListener(SENT_EVENT, sent)
    return () => window.removeEventListener(SENT_EVENT, sent)
  }, [code])

  const d = data.data?.code === code ? data.data : null
  const status: LocationStatus | null = waiting.some((c) => !c.error) ? 'pending' : d?.status ?? null
  const pending = d?.history.filter((h) => h.status === 'pending') ?? []
  const reviewed = d?.history.filter((h) => h.status !== 'pending') ?? []
  const current: [number, number] | null = d?.lat != null && d.lon != null ? [d.lat, d.lon] : null

  return (
    <div ref={card} className="mb-5 scroll-mt-20">
      <Card title="Location verification" action={status && <Badge status={VERIFICATION[status].tone} label={VERIFICATION[status].label} />}>
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-slate-600">
              <MapPin size={15} className="mr-1 inline text-water-600" />
              {current ? (
                <>
                  <a href={mapUrl(...current)} target="_blank" rel="noreferrer" className="tabular-nums underline">{current[0].toFixed(5)}, {current[1].toFixed(5)}</a>
                  {d?.location_source === 'approximate' && <span className="text-amber-700"> · <span>Approximate position</span></span>}
                </>
              ) : d ? <span>No position recorded</span> : <span>{data.error ? 'Current position is not available offline' : 'Loading…'}</span>}
            </p>
            {can('location.capture') && !draft && !waiting.some((c) => !c.error) && (
              <button type="button" onClick={start} className={`${primary} w-full sm:w-auto`}><Crosshair size={16} />Verify Location</button>
            )}
          </div>

          {message && <Notice>{message}</Notice>}

          {draft && (
            <CaptureForm draft={draft} setDraft={setDraft} current={current}
              onSave={async (fix) => {
                const id = crypto.randomUUID()
                await enqueue({ client_id: id, ...fix, note: draft.note.trim() || null, photos: draft.photos, username: me.username, site_code: code, site_name: name })
                setDraft(null)
                setMessage('Saved on this phone. It will be sent when there is internet.')
                void sync(me.username)
              }} />
          )}

          {waiting.map((c) => (
            <div key={c.client_id} className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <p className="tabular-nums">{formatIST(c.captured_at)} · {c.lat.toFixed(5)}, {c.lon.toFixed(5)} · ±{Math.round(c.accuracy_m)} m</p>
              <p className={c.error ? 'text-red-700' : ''}>{c.error ?? 'Waiting to send'}</p>
              <div className="mt-2 flex gap-2">
                <button type="button" className={secondary} onClick={async () => { await enqueue({ ...c, error: undefined }); void sync(me.username) }}>Send now</button>
                {c.error && <button type="button" className={secondary} onClick={() => void discard(c.client_id)}>Remove</button>}
              </div>
            </div>
          ))}

          {pending.map((r) => (
            <Record key={r.id} r={r} current={current} onReviewed={() => { setMessage(''); setVersion((v) => v + 1) }} />
          ))}

          {reviewed.length > 0 && (
            <div>
              <button type="button" onClick={() => setHistory(!history)} aria-expanded={history} className="min-h-11 text-sm font-medium text-water-600 underline">
                <span>{history ? 'Hide history' : 'Show history'}</span> ({reviewed.length})
              </button>
              {history && <div className="mt-2 space-y-3">{reviewed.map((r) => <Record key={r.id} r={r} current={current} />)}</div>}
            </div>
          )}
        </div>
      </Card>
    </div>
  )
}

function CaptureForm({ draft, setDraft, current, onSave }: {
  draft: Draft
  setDraft: (next: Draft | null | ((d: Draft | null) => Draft | null)) => void
  current: [number, number] | null
  onSave: (fix: Fix) => Promise<void>
}) {
  const [listening, setListening] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const stop = useRef<() => void>(() => undefined)

  const listen = useCallback(() => {
    stop.current()
    setError('')
    if (!navigator.geolocation || !window.isSecureContext) {
      setError('This browser cannot read GPS here. Open the app with https.')
      return
    }
    setListening(true)
    setDraft((d) => d && { ...d, fix: null })
    let best = Infinity
    const end = () => { navigator.geolocation.clearWatch(watch); clearTimeout(timer); setListening(false) }
    const watch = navigator.geolocation.watchPosition(
      ({ coords, timestamp }) => {
        if (coords.accuracy >= best) return
        best = coords.accuracy
        setError('')
        setDraft((d) => d && { ...d, fix: { lat: coords.latitude, lon: coords.longitude, accuracy_m: coords.accuracy, captured_at: new Date(timestamp).toISOString() } })
        if (best <= GOOD_M) end()
      },
      (e) => {
        if (best < Infinity) return // keep the fix we already have
        setError(e.code === e.PERMISSION_DENIED
          ? 'Location permission is off. Allow location for this site in the browser settings, then try again.'
          : 'No GPS signal yet. Move into the open and try again.')
        end()
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: LISTEN_MS },
    )
    const timer = setTimeout(end, LISTEN_MS)
    stop.current = end
  }, [setDraft])

  useEffect(() => {
    if (!draft.fix || draft.fix.accuracy_m > WARN_M) listen()
    return () => stop.current()
    // start once when the form opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listen])

  async function addPhotos(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? [])
    e.target.value = ''
    try {
      const added = await Promise.all(files.map(shrink))
      setDraft((d) => d && { ...d, photos: [...d.photos, ...added].slice(0, MAX_PHOTOS) })
    } catch {
      setError('That file is not a usable photo.')
    }
  }

  const f = draft.fix
  const problem = !f ? '' : !inScheme(f) ? 'This position is outside the scheme area, so it cannot be submitted.'
    : f.accuracy_m > MAX_M ? 'GPS is not accurate enough. Move into the open and try again.' : ''

  return (
    <div className="space-y-3 rounded-lg border border-water-200 bg-water-50/50 p-3">
      <div className="text-sm" aria-live="polite">
        {listening && <p className="flex items-center gap-2 text-slate-600"><Loader2 size={15} className="animate-spin" />Reading GPS. Stand at the asset.</p>}
        {f && (
          <>
            <p className="font-semibold tabular-nums text-ink">{f.lat.toFixed(6)}, {f.lon.toFixed(6)}</p>
            <p className={f.accuracy_m > WARN_M ? 'text-amber-700' : 'text-emerald-700'}><span>Accuracy</span> ±{Math.round(f.accuracy_m)} m · {formatIST(f.captured_at)}</p>
            {current && <p className="text-slate-500"><span>Distance from current position:</span> {metres(distance(current, [f.lat, f.lon]))}</p>}
          </>
        )}
        {(problem || error) && <p className="text-red-700">{error || problem}</p>}
      </div>

      <div className="flex flex-wrap gap-2">
        {draft.photos.map((p, i) => (
          <div key={i} className="relative">
            <img src={`data:image/jpeg;base64,${p}`} alt="" className="h-20 w-20 rounded-lg object-cover" />
            <button type="button" aria-label="Remove photo" onClick={() => setDraft((d) => d && { ...d, photos: d.photos.filter((_, j) => j !== i) })}
              className="absolute -right-2 -top-2 rounded-full bg-navy p-1 text-white"><X size={14} /></button>
          </div>
        ))}
      </div>
      {draft.photos.length < MAX_PHOTOS && (
        <div className="flex flex-wrap gap-2">
          <label className={`${secondary} cursor-pointer bg-white`}><Camera size={16} />Take photo
            <input type="file" accept="image/*" capture="environment" onChange={addPhotos} className="sr-only" />
          </label>
          <label className={`${secondary} cursor-pointer bg-white`}><ImagePlus size={16} />Upload photo
            <input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={addPhotos} className="sr-only" />
          </label>
        </div>
      )}

      <input value={draft.note} maxLength={500} onChange={(e) => setDraft((d) => d && { ...d, note: e.target.value })}
        placeholder="Note (optional)" className="min-h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm" />

      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={!f || !!problem || busy} className={primary}
          onClick={async () => {
            setBusy(true)
            stop.current()
            try {
              await onSave(f!)
            } catch {
              setError('Could not save on this phone. Free some storage space and try again.')
              setBusy(false)
            }
          }}>Submit for review</button>
        {!listening && <button type="button" onClick={listen} className={`${secondary} bg-white`}>Read GPS again</button>}
        <button type="button" onClick={() => { stop.current(); setDraft(null) }} className={secondary}>Cancel</button>
      </div>
    </div>
  )
}

function Photo({ id }: { id: string }) {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let made = ''
    let gone = false
    location.photo(id).then((blob) => {
      if (gone) return
      made = URL.createObjectURL(blob)
      setUrl(made)
    }).catch(() => setFailed(true))
    return () => { gone = true; if (made) URL.revokeObjectURL(made) }
  }, [id])
  if (failed) return <span className="text-xs text-slate-400">Photo not available</span>
  if (!url) return <span className="skeleton h-20 w-20 rounded-lg" />
  return <a href={url} target="_blank" rel="noreferrer"><img src={url} alt="Evidence photo" className="h-20 w-20 rounded-lg object-cover" /></a>
}

function Record({ r, current, onReviewed }: { r: LocationRecord; current: [number, number] | null; onReviewed?: () => void }) {
  const me = useMe()
  const { can } = useAuth()
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const own = r.submitted_by.toLowerCase() === me.username.toLowerCase()
  const from: [number, number] | null = r.status === 'pending' ? current
    : r.replaced_lat != null && r.replaced_lon != null ? [r.replaced_lat, r.replaced_lon] : null

  async function decide(decision: 'approve' | 'reject') {
    if (decision === 'reject' && !note.trim()) return setError('Say why you are rejecting this location')
    setBusy(true)
    setError('')
    try {
      await location.review(r.id, decision, note.trim() || null)
      onReviewed?.()
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="space-y-1.5 rounded-lg border border-slate-200 p-3 text-sm text-slate-600">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <a href={mapUrl(r.lat, r.lon)} target="_blank" rel="noreferrer" className="font-semibold tabular-nums text-ink underline">{r.lat.toFixed(6)}, {r.lon.toFixed(6)}</a>
        <Badge status={VERIFICATION[r.status].tone} label={VERIFICATION[r.status].label} />
      </div>
      <p>±{Math.round(r.accuracy_m)} m · {formatIST(r.captured_at)} · {r.submitted_by}</p>
      <p className="text-xs text-slate-400"><span>Received</span> {formatIST(r.received_at)}</p>
      {from && (
        <p className="text-slate-500"><span>{r.status === 'pending' ? 'Distance from current position:' : 'Moved from the previous position:'}</span> {metres(distance(from, [r.lat, r.lon]))}
          {r.replaced_lat != null && <span className="tabular-nums"> ({r.replaced_lat.toFixed(5)}, {r.replaced_lon!.toFixed(5)})</span>}</p>
      )}
      {r.note && <p data-notranslate>“{r.note}”</p>}
      {r.photo_ids.length > 0 && <div className="flex flex-wrap gap-2">{r.photo_ids.map((id) => <Photo key={id} id={id} />)}</div>}
      {r.reviewed_by && <p><span>Reviewed by</span> {r.reviewed_by} · {formatIST(r.reviewed_at!)}{r.review_note && <> · “{r.review_note}”</>}</p>}
      {onReviewed && can('location.verify') && !own && (
        <div className="space-y-2 pt-1">
          <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="Review note (needed to reject)"
            className="min-h-11 w-full rounded-lg border border-slate-200 px-3 text-sm" />
          <div className="flex gap-2">
            <button type="button" disabled={busy} onClick={() => decide('approve')} className={primary}>Approve</button>
            <button type="button" disabled={busy} onClick={() => decide('reject')} className={`${secondary} text-red-700`}>Reject</button>
          </div>
          {error && <p className="text-red-700">{error}</p>}
        </div>
      )}
      {onReviewed && own && <p className="text-xs text-slate-400">Waiting for another officer to review.</p>}
    </div>
  )
}
