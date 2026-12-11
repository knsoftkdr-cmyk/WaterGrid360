import { Eye, EyeOff, KeyRound, Loader2, Lock, LogOut, ShieldCheck, User } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { auth } from '../api'
import { useAuth } from '../auth'

function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-gradient-to-br from-navy via-[#1d4370] to-water-600 p-4">
      {/* soft animated water behind the card */}
      <svg className="pointer-events-none absolute inset-x-0 bottom-0 h-48 w-full opacity-30" viewBox="0 0 1440 200" preserveAspectRatio="none">
        <path className="svg-wave" fill="#60C1E5" d="M0 120 Q 180 80 360 120 T 720 120 T 1080 120 T 1440 120 V200 H0Z" />
        <path className="svg-wave" style={{ animationDelay: '-3s' }} fill="#A0E0EF" opacity=".5" d="M0 150 Q 180 115 360 150 T 720 150 T 1080 150 T 1440 150 V200 H0Z" />
      </svg>
      <div className="fade-up relative w-full max-w-sm rounded-2xl bg-white p-7 shadow-2xl ring-1 ring-white/20">
        <div className="mb-6 flex flex-col items-center text-center">
          <img src="/brand/logo-mark.png" alt="" className="h-16 w-16" />
          <div className="mt-2 text-2xl font-extrabold tracking-tight text-navy">
            WaterGrid<span className="bg-gradient-to-r from-water-400 to-water-600 bg-clip-text text-transparent">360</span>
          </div>
          <div className="text-[10px] font-medium uppercase tracking-[0.2em] text-slate-400">JC Nagi Reddy RWS Scheme · Tadipatri</div>
        </div>
        {children}
        <p className="mt-6 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
          <ShieldCheck size={12} /> Monitoring only · every action is recorded
        </p>
      </div>
    </div>
  )
}

function Field({ icon, ...props }: { icon: ReactNode } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="relative block">
      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400">{icon}</span>
      <input {...props} className="w-full rounded-lg border border-slate-200 bg-slate-50 py-2.5 pl-10 pr-10 text-sm outline-none transition focus:border-water-400 focus:bg-white focus:ring-2 focus:ring-water-200" />
    </label>
  )
}

export function Login() {
  const { signIn } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      await signIn(username.trim(), password)
    } catch (x) {
      setErr((x as Error).message)
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Shell>
      <form onSubmit={submit} className="space-y-3">
        <h1 className="text-center text-sm font-semibold text-slate-600">Sign in to continue</h1>
        <Field icon={<User size={16} />} value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Username or email" autoComplete="username" autoFocus required />
        <div className="relative">
          <Field icon={<Lock size={16} />} type={show ? 'text' : 'password'} value={password} onChange={(e) => setPassword(e.target.value)}
            placeholder="Password" autoComplete="current-password" required />
          <button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'}
            className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-navy">
            {show ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
        <button disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white shadow transition hover:brightness-110 disabled:opacity-60">
          {busy && <Loader2 size={16} className="animate-spin" />} Sign in
        </button>
        <p className="text-center text-[11px] text-slate-400">Forgot your password? Ask your administrator to reset it.</p>
      </form>
    </Shell>
  )
}

/** Password change form; `forced` shows it full-screen after an admin set a temporary password. */
export function ChangePassword({ forced = false, onDone }: { forced?: boolean; onDone?: () => void }) {
  const { refresh, signOut, user } = useAuth()
  const [cur, setCur] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (next !== again) return setMsg({ ok: false, text: 'The new passwords do not match' })
    setBusy(true)
    setMsg(null)
    try {
      await auth.changePassword(cur, next)
      setCur(''); setNext(''); setAgain('')
      setMsg({ ok: true, text: 'Password changed. Other sessions were signed out.' })
      await refresh()
      onDone?.()
    } catch (x) {
      setMsg({ ok: false, text: (x as Error).message })
    } finally {
      setBusy(false)
    }
  }

  const form = (
    <form onSubmit={submit} className="space-y-3">
      {forced && (
        <p className="rounded-lg bg-water-200/40 px-3 py-2 text-xs text-navy">
          Hi <b>{user?.full_name}</b>, you were given a temporary password. Choose your own to continue.
        </p>
      )}
      <Field icon={<Lock size={16} />} type="password" value={cur} onChange={(e) => setCur(e.target.value)} placeholder="Current password" autoComplete="current-password" required />
      <Field icon={<KeyRound size={16} />} type="password" value={next} onChange={(e) => setNext(e.target.value)} placeholder="New password (8+ letters and numbers)" autoComplete="new-password" required />
      <Field icon={<KeyRound size={16} />} type="password" value={again} onChange={(e) => setAgain(e.target.value)} placeholder="Repeat new password" autoComplete="new-password" required />
      {msg && <p className={`rounded-lg px-3 py-2 text-xs ${msg.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'}`}>{msg.text}</p>}
      <button disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white shadow hover:brightness-110 disabled:opacity-60">
        {busy && <Loader2 size={16} className="animate-spin" />} Change password
      </button>
      {forced && (
        <button type="button" onClick={signOut} className="flex w-full items-center justify-center gap-1.5 text-xs text-slate-500 hover:text-navy">
          <LogOut size={13} /> Sign out
        </button>
      )}
    </form>
  )
  return forced ? <Shell>{form}</Shell> : form
}
