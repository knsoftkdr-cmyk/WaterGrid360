import { useState, type FormEvent } from 'react'
import { certificates, download, type MeterCertificate as Certificate } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { Loading, Notice } from './ui'

const MAX_PDF = 8 * 1024 * 1024
const EMPTY = { serial_number: '', certificate_number: '', calibration_date: '', expiry_date: '' }
const FIELDS = [
  ['serial_number', 'Meter serial number', 'text'], ['certificate_number', 'Certificate number', 'text'],
  ['calibration_date', 'Calibration date', 'date'], ['expiry_date', 'Expiry date', 'date'],
] as const

const status = (days: number) =>
  days < 0 ? ['Expired', 'bg-red-50 text-red-700'] : days <= 30 ? [`Expires in ${days} d`, 'bg-amber-50 text-amber-700'] : ['Valid', 'bg-emerald-50 text-emerald-700']

export function MeterCertificate({ code }: { code: string }) {
  const { can } = useAuth()
  const list = useLoad(() => certificates.list(code), code)
  const [added, setAdded] = useState<Certificate[]>([])
  const [form, setForm] = useState(EMPTY)
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const rows = [...added.filter((a) => !list.data?.some((c) => c.id === a.id)), ...(list.data ?? [])]
    .sort((a, b) => b.calibration_date.localeCompare(a.calibration_date))

  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e))

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const el = e.currentTarget
    if (!file) return setError('Choose a PDF file')
    if (!file.name.toLowerCase().endsWith('.pdf')) return setError('Upload a PDF file')
    if (file.size > MAX_PDF) return setError('The file is larger than 8 MB')
    setBusy(true)
    setError('')
    try {
      const row = await certificates.upload(code, file, form)
      setAdded((a) => [row, ...a])
      setForm(EMPTY)
      setFile(null)
      el.reset()
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  const view = async (id: string) => {
    const tab = window.open('', '_blank') // open now, before the await, so it is not blocked as a pop-up
    if (!tab) return setError('Allow pop-ups to view the certificate')
    tab.opener = null
    try {
      tab.location.href = await certificates.viewUrl(id)
    } catch (err) {
      tab.close()
      fail(err)
    }
  }

  return (
    <section className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white">
      <h2 className="border-b border-slate-200 bg-slate-50/70 px-5 py-2.5 text-[12px] font-semibold uppercase tracking-wider text-slate-500">Meter certificate</h2>
      <div className="space-y-4 p-5 text-sm">
        {error && <Notice kind="error">{error}</Notice>}
        {list.error && <Notice kind="error">{list.error}</Notice>}
        {list.loading && !list.data ? <Loading /> : !rows.length ? (!list.error && <p className="text-slate-500">No certificate uploaded for this meter.</p>) : (
          <ul className="divide-y divide-slate-100">
            {rows.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <div className="font-medium text-ink">
                    {c.certificate_number} <span className={`ml-1 rounded-full px-2 py-0.5 text-[11px] ${status(c.days_left)[1]}`}>{status(c.days_left)[0]}</span>
                  </div>
                  <div className="text-slate-500">Serial {c.serial_number} · Calibrated {c.calibration_date} · Expires {c.expiry_date}</div>
                  <div className="text-[11px] text-slate-400">{c.filename} · uploaded by {c.uploaded_by}</div>
                </div>
                <div className="flex gap-3 font-medium text-water-600">
                  <button type="button" className="hover:underline" onClick={() => view(c.id)}>View</button>
                  <button type="button" className="hover:underline" onClick={() => download(`/api/v1/certificates/${c.id}/file?download=true`, c.filename).catch(fail)}>Download</button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {can('assets.manage') && (
          <form onSubmit={submit} className="grid gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2 lg:grid-cols-4">
            {FIELDS.map(([key, label, type]) => (
              <label key={key} className="grid gap-1 text-slate-500">
                {label}
                <input required type={type} maxLength={100} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-ink" />
              </label>
            ))}
            <label className="grid gap-1 text-slate-500 sm:col-span-2">
              Certificate PDF (max 8 MB)
              <input required type="file" accept="application/pdf,.pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </label>
            <button type="submit" disabled={busy} className="self-end rounded-lg bg-water-400 px-4 py-2 font-medium text-navy disabled:opacity-50">
              {busy ? 'Uploading…' : 'Upload certificate'}
            </button>
          </form>
        )}
      </div>
    </section>
  )
}
