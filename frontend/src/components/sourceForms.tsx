/** Small form helpers shared by the Source risk screens. */
import { useState, type FormEvent, type ReactNode } from 'react'
import { Badge, Notice } from './ui'

export const STATUS: Record<string, string> = { not_assessed: 'Not assessed', pending: 'Pending approval', approved: 'Approved', rejected: 'Rejected', verified: 'Verified', draft: 'Draft', retired: 'Retired' }
export const input = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-water-500'
export const primary = 'rounded-lg bg-water-400 px-3.5 py-2 text-sm font-semibold text-navy disabled:opacity-50'
export const link = 'text-sm font-medium text-water-700 hover:underline'
export const today = () => new Date(Date.now() + 5.5 * 3600_000).toISOString().slice(0, 10) // IST
export const State = ({ s }: { s: string }) => <Badge status={s === 'approved' || s === 'verified' ? 'ok' : s === 'pending' || s === 'draft' ? 'due_soon' : 'none'} label={STATUS[s] ?? s} />

export const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <label className="block text-xs font-medium text-slate-500"><span className="mb-1 block">{label}</span>{children}</label>
)
export const Select = ({ name, options, value, onChange, required = true }: { name?: string; options: [string, string][]; value?: string; onChange?: (v: string) => void; required?: boolean }) => (
  <select name={name} required={required} value={value} onChange={onChange && ((e) => onChange(e.target.value))} className={input}>
    {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
  </select>
)

/** Runs a save, shows the server's message if it fails, and reloads on success. */
export function useAction(done: () => void) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    try { await fn(); done(); return true } catch (e) { setError((e as Error).message); return false } finally { setBusy(false) }
  }
  return { run, busy, error }
}

/** Advanced or occasional items, closed until asked for. */
export const More = ({ title, children }: { title: string; children: ReactNode }) => (
  <details className="rounded-lg border border-slate-200 bg-white px-5 py-3 text-sm">
    <summary className="cursor-pointer font-medium text-slate-600">{title}</summary>
    <div className="space-y-3 pt-3">{children}</div>
  </details>
)

/** A form that stays closed until asked for. */
export function AddForm({ label, done, save, children }: { label: string; done: () => void; save: (f: Record<string, string>, form: HTMLFormElement) => Promise<unknown>; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const { run, busy, error } = useAction(done)
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    if (await run(() => save(Object.fromEntries(new FormData(form)) as Record<string, string>, form))) setOpen(false)
  }
  if (!open) return <button type="button" className={link} onClick={() => setOpen(true)}>+ {label}</button>
  return (
    <form onSubmit={submit} className="my-3 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2 lg:grid-cols-3">
      {children}
      {error && <div className="col-span-full"><Notice kind="error">{error}</Notice></div>}
      <div className="col-span-full flex gap-3">
        <button className={primary} disabled={busy}>{label}</button>
        <button type="button" className={link} onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </form>
  )
}
