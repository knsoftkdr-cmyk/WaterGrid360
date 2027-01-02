import { KeyRound, Loader2, Lock, Plus, ShieldCheck, UserCheck, UserX, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { users, type Role, type UserRow } from '../api'
import { forgetPeople, useMe } from '../auth'
import { formatIST, useLoad } from '../hooks'

const ROLE_TONE: Record<string, string> = {
  viewer: 'bg-slate-100 text-slate-700',
  operator: 'bg-water-200/60 text-navy',
  engineer: 'bg-water-600/15 text-water-700',
  supervisor: 'bg-amber-100 text-amber-800',
  ops_manager: 'bg-red-50 text-red-700',
  admin: 'bg-navy text-white',
  dtu_officer: 'bg-emerald-50 text-emerald-700',
}
const PERM_LABEL: Record<string, string> = {
  'incident.create': 'Raise incidents',
  'incident.work': 'Work on assigned incidents',
  'incident.assign': 'Assign incidents',
  'incident.approve': 'Approve / send back fixes',
  'incident.escalate': 'Escalate incidents',
  'equipment.authorize': 'Authorise equipment work',
  'quality.acknowledge': 'Acknowledge data issues',
  'quality.manage': 'Assign & resolve data issues',
  'users.manage': 'Manage users',
  'location.capture': 'Capture site locations',
  'location.verify': 'Approve / reject site locations',
}
const input = 'w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-water-400 focus:ring-2 focus:ring-water-200'

export function RolePill({ role, roles }: { role: string; roles?: Role[] }) {
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${ROLE_TONE[role] ?? 'bg-slate-100'}`}>{roles?.find((r) => r.code === role)?.name ?? role}</span>
}

export function Users() {
  const me = useMe()
  const [version, setVersion] = useState(0)
  const list = useLoad(() => users.list(), version)
  const roles = useLoad(() => users.roles())
  const [adding, setAdding] = useState(false)
  const [reset, setReset] = useState<UserRow | null>(null)
  const [err, setErr] = useState('')

  const update = async (u: UserRow, body: Parameters<typeof users.update>[1]) => {
    setErr('')
    try {
      await users.update(u.id, body)
      forgetPeople()
      setVersion((v) => v + 1)
    } catch (x) {
      setErr((x as Error).message)
    }
  }

  const rows = list.data ?? []
  return (
    <div className="space-y-5">
      <div className="grid gap-3 md:grid-cols-4">
        {(roles.data ?? []).map((r) => (
          <div key={r.code} className="fade-up rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200/70">
            <div className="flex items-center justify-between">
              <RolePill role={r.code} roles={roles.data ?? undefined} />
              <span className="text-2xl font-bold text-navy">{rows.filter((u) => u.active && u.role === r.code).length}</span>
            </div>
            <p className="mt-2 text-xs text-slate-500">{r.description}</p>
            <ul className="mt-2 space-y-0.5 text-[11px] text-slate-600">
              {r.permissions.length === 0 && <li className="text-slate-400">View every page</li>}
              {r.permissions.map((p) => <li key={p}>✓ {PERM_LABEL[p] ?? p}</li>)}
            </ul>
          </div>
        ))}
      </div>

      <div className="rounded-xl bg-white shadow-sm ring-1 ring-slate-200/70">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h2 className="font-semibold text-navy">Users</h2>
          <button onClick={() => setAdding(true)} className="flex items-center gap-1.5 rounded-lg bg-water-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-navy">
            <Plus size={15} /> Add user
          </button>
        </div>
        {err && <p className="mx-4 mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wide text-slate-500">
              <tr><th className="px-4 py-2">Name</th><th className="px-4 py-2">Username</th><th className="px-4 py-2">Role</th>
                <th className="px-4 py-2">Status</th><th className="px-4 py-2">Last sign-in</th><th className="px-4 py-2 text-right">Actions</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((u) => {
                const self = u.id === me.id
                return (
                  <tr key={u.id} className={u.active ? '' : 'opacity-50'}>
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-ink">{u.full_name}{self && <span className="ml-1.5 text-[11px] text-slate-400">(you)</span>}</div>
                      <div className="text-[11px] text-slate-400">{[u.email, u.phone].filter(Boolean).join(' · ')}</div>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs">{u.username}</td>
                    <td className="px-4 py-2.5">
                      {self ? <RolePill role={u.role} roles={roles.data ?? undefined} /> : (
                        <select value={u.role} onChange={(e) => update(u, { role: e.target.value })} className="rounded-md border border-slate-200 px-2 py-1 text-xs">
                          {(roles.data ?? []).map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
                        </select>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-xs">
                      {!u.active ? <span className="text-slate-500">Disabled</span>
                        : u.locked ? <span className="flex items-center gap-1 text-red-600"><Lock size={12} />Locked</span>
                        : u.must_change_password ? <span className="text-amber-600">Temporary password</span>
                        : <span className="text-emerald-600">Active</span>}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-slate-500">{u.last_login_at ? formatIST(u.last_login_at) : 'Never'}</td>
                    <td className="px-4 py-2.5 text-right">
                      {!self && (
                        <div className="flex justify-end gap-1.5">
                          <button onClick={() => setReset(u)} className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-water-700 hover:bg-water-200/40"><KeyRound size={13} />Reset password</button>
                          <button onClick={() => update(u, { active: !u.active })} className={`flex items-center gap-1 rounded-md px-2 py-1 text-xs ${u.active ? 'text-red-600 hover:bg-red-50' : 'text-emerald-700 hover:bg-emerald-50'}`}>
                            {u.active ? <><UserX size={13} />Disable</> : <><UserCheck size={13} />Enable</>}
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p className="flex items-center gap-1.5 border-t border-slate-100 px-4 py-2.5 text-[11px] text-slate-400">
          <ShieldCheck size={12} /> Changing a role, disabling a user or resetting a password signs them out everywhere. Every change is in the audit log.
        </p>
      </div>

      {adding && <AddUser roles={roles.data ?? []} onClose={() => setAdding(false)} onDone={() => { setAdding(false); forgetPeople(); setVersion((v) => v + 1) }} />}
      {reset && <ResetPassword user={reset} onClose={() => setReset(null)} onDone={() => { setReset(null); setVersion((v) => v + 1) }} />}
    </div>
  )
}

function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  // Portal to <body>: the page's fade-in transform would otherwise trap a fixed overlay inside the content box.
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

function AddUser({ roles, onClose, onDone }: { roles: Role[]; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ full_name: '', username: '', role: 'operator', email: '', phone: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value })

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      await users.create({ ...f, username: f.username.trim().toLowerCase(), full_name: f.full_name.trim(),
        email: f.email.trim() || undefined, phone: f.phone.trim() || undefined })
      onDone()
    } catch (x) {
      setErr((x as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Drawer title="Add user" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3 text-sm">
        <label className="block">Full name<input className={input} value={f.full_name} onChange={set('full_name')} required minLength={2} placeholder="e.g. K. Ravi Kumar" /></label>
        <label className="block">Username<input className={input} value={f.username} onChange={set('username')} required pattern="[A-Za-z0-9._\-]{3,40}" placeholder="e.g. ravi.k" /></label>
        <label className="block">Role
          <select className={input} value={f.role} onChange={set('role')}>
            {roles.map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
          </select>
          <span className="text-[11px] text-slate-500">{roles.find((r) => r.code === f.role)?.description}</span>
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">Email<input className={input} type="email" value={f.email} onChange={set('email')} /></label>
          <label className="block">Phone<input className={input} value={f.phone} onChange={set('phone')} /></label>
        </div>
        <label className="block">Temporary password<input className={input} type="text" value={f.password} onChange={set('password')} required autoComplete="off" />
          <span className="text-[11px] text-slate-500">8+ characters, letters and numbers. They must change it at first sign-in.</span>
        </label>
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
        <button disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-lg bg-water-600 py-2.5 font-semibold text-white hover:bg-navy disabled:opacity-60">
          {busy && <Loader2 size={15} className="animate-spin" />} Create user
        </button>
      </form>
    </Drawer>
  )
}

function ResetPassword({ user, onClose, onDone }: { user: UserRow; onClose: () => void; onDone: () => void }) {
  const [password, setPassword] = useState('')
  const [err, setErr] = useState('')
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    try {
      await users.update(user.id, { password })
      onDone()
    } catch (x) {
      setErr((x as Error).message)
    }
  }
  return (
    <Drawer title={`Reset password · ${user.full_name}`} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3 text-sm">
        <p className="text-slate-600">Give them a temporary password. They will be signed out and must choose a new one at next sign-in. This also unlocks the account.</p>
        <label className="block">Temporary password<input className={input} value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="off" /></label>
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
        <button className="w-full rounded-lg bg-water-600 py-2.5 font-semibold text-white hover:bg-navy">Reset password</button>
      </form>
    </Drawer>
  )
}
