import { useEffect, useState } from 'react'
import { api } from '../api'
import { tr } from '../i18n'

type Details = { full_name: string; username: string; role_name: string; email: string | null; phone: string | null }

export function Profile() {
  const [me, setMe] = useState<Details | null>(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)
  const [phone, setPhone] = useState('')
  const [saveError, setSaveError] = useState('')

  useEffect(() => {
    api.myProfile().then(setMe).catch(() => setError('Could not load profile'))
  }, [])

  if (error) return <p className="p-4 text-red-600">{tr(error)}</p>
  if (!me) return <p className="p-4 text-slate-500">{tr('Loading...')}</p>

  const save = () => {
    setSaveError('')
    api.saveMyPhone(phone.trim())
      .then((r) => { setMe({ ...me, phone: r.phone }); setEditing(false) })
      .catch(() => setSaveError('Could not save. Use only numbers, spaces, + or -'))
  }

  const rows = [
    ['Name', me.full_name],
    ['Username', me.username],
    ['Role', me.role_name],
    ['Phone number', me.phone],
    ['Email', me.email],
  ]

  return (
    <div className="max-w-xl rounded-xl bg-white p-6 shadow ring-1 ring-slate-200">
      <h1 className="mb-4 text-lg font-semibold text-navy">{tr('Profile')}</h1>
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 border-b border-slate-100 py-3 text-sm">
          <span className="text-slate-500">{tr(label as string)}</span>
          <span className="font-medium text-ink">{value || tr('Not added')}</span>
        </div>
      ))}
      {editing ? (
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <input value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={20} placeholder={tr('Phone number')} className="rounded-lg border border-slate-300 px-3 py-2" />
          <button type="button" onClick={save} className="rounded-lg bg-water-600 px-4 py-2 text-white">{tr('Save')}</button>
          <button type="button" onClick={() => { setEditing(false); setSaveError('') }} className="text-slate-500">{tr('Cancel')}</button>
        </div>
      ) : (
        <button type="button" onClick={() => { setPhone(me.phone ?? ''); setEditing(true) }} className="mt-4 rounded-lg bg-water-600 px-4 py-2 text-sm text-white">{tr('Edit phone number')}</button>
      )}
      {saveError && <p className="mt-2 text-sm text-red-600">{tr(saveError)}</p>}
    </div>
  )
}