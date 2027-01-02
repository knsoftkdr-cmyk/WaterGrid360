/** Task 066: verification of one device, on its details page. */
import { Camera, X } from 'lucide-react'
import { useEffect, useState, type ChangeEvent } from 'react'
import { deviceVerification as dv, type AssetCondition, type DeviceVerification, type OperationalStatus } from '../api'
import { useAuth, useMe } from '../auth'
import { mirrantType } from '../deviceKinds'
import { formatIST, useLoad } from '../hooks'
import { shrink, VERIFICATION } from './LocationVerification'
import { Badge, Card, Notice } from './ui'

const CONDITION: Record<AssetCondition, string> = { good: 'Good', fair: 'Fair', poor: 'Poor', damaged: 'Damaged' }
const OPERATION: Record<OperationalStatus, string> = { working: 'Working', partly_working: 'Partly working', not_working: 'Not working' }
const MAX_PHOTOS = 3

const primary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-navy px-4 py-2 text-sm font-medium text-white disabled:opacity-50'
const secondary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700'
const field = 'min-h-11 w-full rounded-lg border border-slate-200 px-3 text-sm'

export function AssetVerification({ code }: { code: string }) {
  const { can } = useAuth()
  const [version, setVersion] = useState(0)
  const data = useLoad(() => dv.overview(code), `${code}-${version}`)
  const [open, setOpen] = useState(false)
  const [history, setHistory] = useState(false)
  const reload = () => { setOpen(false); setVersion((v) => v + 1) }

  const d = data.data
  if (!d) return data.error ? <div className="mb-5"><Notice kind="error">{data.error}</Notice></div> : null
  const a = d.asset
  const [last, ...older] = d.history
  const rows = [
    ['Asset ID', a.vendor_device_id ?? a.code], ['Name', a.name], ['Type', mirrantType(a.vendor_device_type)],
    ['Site', a.site_name], ['Serial number', a.serial_number ?? 'Not recorded'],
    ['Condition', a.asset_condition ? CONDITION[a.asset_condition] : 'Not verified'],
    ['Operation', a.operational_status ? OPERATION[a.operational_status] : 'Not verified'],
  ]

  return (
    <div className="mt-6 mb-5">
      <Card title="Asset verification" action={<Badge status={VERIFICATION[d.status].tone} label={VERIFICATION[d.status].label} />}>
        <div className="space-y-4">
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
            {rows.map(([k, v]) => <div key={k}><dt className="text-slate-500">{k}</dt><dd className="font-medium text-ink">{v}</dd></div>)}
          </dl>
          {a.verified_at && <p className="text-xs text-slate-500">Last verified by {a.verified_by}, {formatIST(a.verified_at)}</p>}

          {last && <Record r={last} onReviewed={reload} />}

          {can('location.capture') && d.status !== 'pending' && !open && (
            <button type="button" className={primary} onClick={() => setOpen(true)}>
              {d.status === 'rejected' ? 'Correct and resubmit' : 'Verify asset'}
            </button>
          )}
          {open && (
            <Form code={code} serial={(d.status === 'rejected' ? last.serial_number : null) ?? a.serial_number}
              previous={d.status === 'rejected' ? last : null} onDone={reload} onCancel={() => setOpen(false)} />
          )}

          {older.length > 0 && (
            <div>
              <button type="button" aria-expanded={history} onClick={() => setHistory(!history)} className="min-h-11 text-sm font-medium text-water-600 underline">
                {history ? 'Hide history' : 'Show history'} ({older.length})
              </button>
              {history && <div className="mt-2 space-y-3">{older.map((r) => <Record key={r.id} r={r} />)}</div>}
            </div>
          )}
        </div>
      </Card>
    </div>
  )
}

function Form({ code, serial, previous, onDone, onCancel }: {
  code: string; serial: string | null; previous: DeviceVerification | null; onDone: () => void; onCancel: () => void
}) {
  const [serialNo, setSerial] = useState(serial ?? '')
  const [condition, setCondition] = useState<AssetCondition | null>(previous?.asset_condition ?? null)
  const [operation, setOperation] = useState<OperationalStatus | null>(previous?.operational_status ?? null)
  const [note, setNote] = useState(previous?.note ?? '')
  const [photos, setPhotos] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ready = condition && operation && (photos.length || previous)

  async function add(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? [])
    e.target.value = ''
    try {
      const added = await Promise.all(files.map(shrink))
      setPhotos((p) => [...p, ...added].slice(0, MAX_PHOTOS))
    } catch {
      setError('That file is not a usable photo.')
    }
  }

  async function submit() {
    setBusy(true)
    setError('')
    try {
      await dv.submit(code, { serial_number: serialNo.trim() || null, asset_condition: condition!, operational_status: operation!, note: note.trim() || null, photos })
      onDone()
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  const choice = <T extends string>(title: string, options: Record<T, string>, value: T | null, set: (v: T) => void) => (
    <fieldset>
      <legend className="mb-1 text-sm font-medium text-slate-700">{title}</legend>
      <div className="flex flex-wrap gap-2">
        {(Object.keys(options) as T[]).map((k) => (
          <button key={k} type="button" aria-pressed={value === k} onClick={() => set(k)} className={value === k ? primary : secondary}>{options[k]}</button>
        ))}
      </div>
    </fieldset>
  )

  return (
    <div className="space-y-3 rounded-lg border border-water-200 bg-water-50/50 p-3">
      <p className="text-sm text-slate-600">Check the details above against the device. Note anything that does not match.</p>
      <label className="block text-sm font-medium text-slate-700">Serial number
        <input value={serialNo} maxLength={100} onChange={(e) => setSerial(e.target.value)} className={`${field} mt-1 bg-white`} />
      </label>
      {choice('Physical condition', CONDITION, condition, setCondition)}
      {choice('Operational status', OPERATION, operation, setOperation)}
      <div className="flex flex-wrap items-center gap-2">
        {photos.map((p, i) => (
          <div key={i} className="relative">
            <img src={`data:image/jpeg;base64,${p}`} alt="" className="h-20 w-20 rounded-lg object-cover" />
            <button type="button" aria-label="Remove photo" onClick={() => setPhotos(photos.filter((_, j) => j !== i))}
              className="absolute -right-2 -top-2 rounded-full bg-navy p-1 text-white"><X size={14} /></button>
          </div>
        ))}
        {photos.length < MAX_PHOTOS && (
          <label className={`${secondary} cursor-pointer`}><Camera size={16} />Add photo
            <input type="file" accept="image/*" multiple onChange={add} className="sr-only" />
          </label>
        )}
      </div>
      {previous && <p className="text-xs text-slate-500">Earlier photos are kept unless you add new ones.</p>}
      <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" className={`${field} bg-white`} />
      {error && <p className="text-sm text-red-700">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={!ready || busy} onClick={submit} className={primary}>Submit for review</button>
        <button type="button" onClick={onCancel} className={secondary}>Cancel</button>
      </div>
      {!ready && <p className="text-xs text-slate-500">Choose condition and status, and add a photo.</p>}
    </div>
  )
}

function Photo({ id }: { id: string }) {
  const [url, setUrl] = useState('')
  useEffect(() => {
    let made = ''
    let gone = false
    dv.photo(id).then((blob) => {
      if (gone) return
      made = URL.createObjectURL(blob)
      setUrl(made)
    }).catch(() => undefined)
    return () => { gone = true; if (made) URL.revokeObjectURL(made) }
  }, [id])
  return url ? <a href={url} target="_blank" rel="noreferrer"><img src={url} alt="Evidence photo" className="h-20 w-20 rounded-lg object-cover" /></a> : null
}

function Record({ r, onReviewed }: { r: DeviceVerification; onReviewed?: () => void }) {
  const me = useMe()
  const { can } = useAuth()
  const [reason, setReason] = useState('')
  const [corrections, setCorrections] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const own = r.submitted_by.toLowerCase() === me.username.toLowerCase()

  async function decide(decision: 'approve' | 'reject') {
    if (decision === 'reject' && !reason.trim()) return setError('Give a reason for rejecting')
    setBusy(true)
    setError('')
    try {
      await dv.review(r.id, decision, reason.trim() || null, corrections.trim() || null)
      onReviewed?.()
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="space-y-1.5 rounded-lg border border-slate-200 p-3 text-sm text-slate-600">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>Submitted by {r.submitted_by}, {formatIST(r.submitted_at)}</span>
        <Badge status={VERIFICATION[r.status].tone} label={VERIFICATION[r.status].label} />
      </div>
      <p className="font-medium text-ink">{CONDITION[r.asset_condition]} condition · {OPERATION[r.operational_status]}{r.serial_number && ` · Serial ${r.serial_number}`}</p>
      {r.note && <p data-notranslate>“{r.note}”</p>}
      <div className="flex flex-wrap gap-2">{r.photo_ids.map((id) => <Photo key={id} id={id} />)}</div>
      {r.reviewed_by && <p>Reviewed by {r.reviewed_by}, {formatIST(r.reviewed_at!)}{r.review_note && `: ${r.review_note}`}</p>}
      {r.corrections && <p className="text-red-700">Corrections needed: {r.corrections}</p>}
      {onReviewed && r.status === 'pending' && can('location.verify') && !own && (
        <div className="space-y-2 pt-1">
          <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Reason (needed to reject)" className={field} />
          <input value={corrections} maxLength={500} onChange={(e) => setCorrections(e.target.value)} placeholder="Corrections needed (if any)" className={field} />
          <div className="flex gap-2">
            <button type="button" disabled={busy} onClick={() => decide('approve')} className={primary}>Approve</button>
            <button type="button" disabled={busy} onClick={() => decide('reject')} className={`${secondary} text-red-700`}>Reject</button>
          </div>
          {error && <p className="text-red-700">{error}</p>}
        </div>
      )}
      {onReviewed && r.status === 'pending' && own && <p className="text-xs text-slate-400">Waiting for another officer to review.</p>}
    </div>
  )
}
