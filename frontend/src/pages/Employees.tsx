import { Plus, X } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { hr, type Employee, type EmploymentType, type EmployeeStatus } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { DeploymentRegister } from '../components/DeploymentRegister'
import { StaffGap } from '../components/StaffGap'

const TYPES: Record<EmploymentType, string> = { permanent: 'Permanent', daily_rated: 'Daily-rated', contract: 'Contract' }
const STATUSES: Record<EmployeeStatus, string> = { active: 'Active', long_leave: 'Long leave', retired: 'Retired', left: 'Left' }
const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-water-400'
const button = 'rounded-lg bg-water-600 px-3 py-2 text-sm font-semibold text-white hover:bg-navy disabled:opacity-60'
const today = () => new Date().toLocaleDateString('en-CA')

export function Employees() {
  const { can } = useAuth()
  const manage = can('hr.manage')
  const [version, setVersion] = useState(0)
  const list = useLoad(() => hr.list(), version)
  const [adding, setAdding] = useState(false)
  const [open, setOpen] = useState<Employee | null>(null)
  const [err, setErr] = useState('')
  const reload = () => setVersion((v) => v + 1)

  const setStatus = async (e: Employee, status: EmployeeStatus) => {
    setErr('')
    try {
      await hr.update(e.id, { status })
      reload()
    } catch (x) {
      setErr((x as Error).message)
    }
  }

  return (
    <div className="rounded-xl bg-white shadow-sm ring-1 ring-slate-200/70">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <h2 className="font-semibold text-navy">Employees</h2>
        {manage && <button onClick={() => setAdding(true)} className={`flex items-center gap-1.5 ${button}`}><Plus size={15} /> Add employee</button>}
      </div>
      {(err || list.error) && <p className="mx-4 mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err || String(list.error)}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-[11px] uppercase text-slate-500">
            <tr>{['Code', 'Name', 'Designation', 'Type', 'Status', ''].map((h) => <th key={h} className="px-4 py-2">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(list.data ?? []).map((e) => (
              <tr key={e.id}>
                <td className="px-4 py-2 font-mono text-xs">{e.employee_code}</td>
                <td className="px-4 py-2 font-medium">{e.full_name}</td>
                <td className="px-4 py-2">{e.designation}</td>
                <td className="px-4 py-2">{TYPES[e.employment_type]}</td>
                <td className="px-4 py-2">
                  <select disabled={!manage} value={e.status} onChange={(x) => setStatus(e, x.target.value as EmployeeStatus)} className="rounded-md border border-slate-200 px-2 py-1 text-xs">
                    {Object.entries(STATUSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </td>
                <td className="px-4 py-2 text-right"><button onClick={() => setOpen(e)} className="text-xs text-water-700 hover:underline">Postings</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {list.data?.length === 0 && <p className="px-4 py-4 text-sm text-slate-500">No employees yet.</p>}
      {adding && <AddEmployee onClose={() => setAdding(false)} onDone={() => { setAdding(false); reload() }} />}
      <DeploymentRegister />
      <StaffGap />
      {open && <Postings employee={open} manage={manage} onClose={() => setOpen(null)} />}
    </div>
  )
}

function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return createPortal(
    <div className="fixed inset-0 z-[60] flex justify-end bg-black/30" onClick={onClose}>
      <div className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-navy">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="text-slate-400 hover:text-navy"><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  )
}

function AddEmployee({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ employee_code: '', full_name: '', designation: '', qualification: '', employment_type: 'permanent' as EmploymentType, joined_on: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value })
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      await hr.create({ ...f, qualification: f.qualification || undefined, joined_on: f.joined_on || undefined })
      onDone()
    } catch (x) {
      setErr((x as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Drawer title="Add employee" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3 text-sm">
        <label className="block">Employee code<input className={input} value={f.employee_code} onChange={set('employee_code')} required minLength={2} maxLength={30} /></label>
        <label className="block">Full name<input className={input} value={f.full_name} onChange={set('full_name')} required minLength={2} /></label>
        <label className="block">Designation<input className={input} value={f.designation} onChange={set('designation')} required minLength={2} /></label>
        <label className="block">Qualification<input className={input} value={f.qualification} onChange={set('qualification')} /></label>
        <label className="block">Employment type
          <select className={input} value={f.employment_type} onChange={set('employment_type')}>
            {Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="block">Joined on<input className={input} type="date" value={f.joined_on} onChange={set('joined_on')} /></label>
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
        <button disabled={busy} className={`w-full ${button}`}>Save</button>
      </form>
    </Drawer>
  )
}

function Postings({ employee, manage, onClose }: { employee: Employee; manage: boolean; onClose: () => void }) {
  const [version, setVersion] = useState(0)
  const list = useLoad(() => hr.postings(employee.id), version)
  const sites = useLoad(() => hr.sites())
  const [site, setSite] = useState('')
  const [from, setFrom] = useState(today())
  const [fte, setFte] = useState('1')
  const [err, setErr] = useState('')
  const run = async (action: () => Promise<unknown>) => {
    setErr('')
    try {
      await action()
      setVersion((v) => v + 1)
    } catch (x) {
      setErr((x as Error).message)
    }
  }
  return (
    <Drawer title={`Postings: ${employee.full_name}`} onClose={onClose}>
      <ul className="mb-4 divide-y divide-slate-100 text-sm">
        {(list.data ?? []).map((p) => (
          <li key={p.id} className="flex items-center justify-between py-2">
            <span>{p.site_name}<span className="block text-xs text-slate-500">{p.from_date} to {p.to_date ?? 'now'} · FTE {p.fte}</span></span>
            {manage && !p.to_date && <button onClick={() => run(() => hr.endPosting(p.id, today()))} className="text-xs text-red-600 hover:underline">End today</button>}
          </li>
        ))}
        {list.data?.length === 0 && <li className="py-2 text-slate-500">No postings yet.</li>}
      </ul>
      {manage && (
        <form onSubmit={(e) => { e.preventDefault(); run(() => hr.addPosting(employee.id, { site_code: site, from_date: from, fte: Number(fte) })) }} className="space-y-3 text-sm">
          <label className="block">Site
            <select className={input} value={site} onChange={(e) => setSite(e.target.value)} required>
              <option value="">Select a site</option>
              {(sites.data ?? []).map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
            </select>
          </label>
          <label className="block">From<input className={input} type="date" value={from} onChange={(e) => setFrom(e.target.value)} required /></label>
          <label className="block">FTE (1 = full time)<input className={input} type="number" min="0.01" max="1" step="0.01" value={fte} onChange={(e) => setFte(e.target.value)} required /></label>
          <button className={`w-full ${button}`}>Add posting</button>
        </form>
      )}
      {err && <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
    </Drawer>
  )
}
