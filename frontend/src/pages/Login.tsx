import { ArrowLeft, CheckCircle2, ClipboardList, Eye, EyeOff, KeyRound, Loader2, Lock, LogOut, Mail, Search, ShieldCheck, User } from 'lucide-react'
import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { auth } from '../api'
import { LanguageMenu } from '../components/LanguageMenu'
import { tr } from '../i18n'
import { useAuth } from '../auth'

export function Shell({ children, wide = false, note }: { children: ReactNode; wide?: boolean; note?: string }) {
  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-gradient-to-br from-navy via-[#1d4370] to-water-600 p-4">
      {/* soft animated water behind the card */}
      <svg className="pointer-events-none absolute inset-x-0 bottom-0 h-48 w-full opacity-30" viewBox="0 0 1440 200" preserveAspectRatio="none">
        <path className="svg-wave" fill="#60C1E5" d="M0 120 Q 180 80 360 120 T 720 120 T 1080 120 T 1440 120 V200 H0Z" />
        <path className="svg-wave" style={{ animationDelay: '-3s' }} fill="#A0E0EF" opacity=".5" d="M0 150 Q 180 115 360 150 T 720 150 T 1080 150 T 1440 150 V200 H0Z" />
      </svg>
      <div className="absolute right-4 top-4"><LanguageMenu /></div>
      <div className={`fade-up relative w-full ${wide ? 'max-w-xl' : 'max-w-sm'} rounded-2xl bg-white p-7 shadow-2xl ring-1 ring-white/20`}>
        <div className="mb-6 flex flex-col items-center text-center">
          <img src="/brand/logo-mark.png" alt="" className="h-16 w-16" />
          <div className="mt-2 text-2xl font-extrabold tracking-tight text-navy">
            WaterGrid<span className="bg-gradient-to-r from-water-400 to-water-600 bg-clip-text text-transparent">360</span>
          </div>
          <div className="text-[10px] font-medium uppercase tracking-[0.2em] text-slate-400">JC Nagi Reddy RWS Scheme · Tadipatri</div>
        </div>
        {children}
        <p className="mt-6 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
          <ShieldCheck size={12} /> {tr(note ?? 'Monitoring only · every action is recorded')}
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
  const [forgot, setForgot] = useState(false)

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

  if (forgot) return <Shell><ForgotPassword initial={username} onBack={() => setForgot(false)} /></Shell>
  return (
    <Shell>
      <form onSubmit={submit} className="space-y-3">
        <h1 className="text-center text-sm font-semibold text-slate-600">{tr('Sign in to continue')}</h1>
        <Field icon={<User size={16} />} value={username} onChange={(e) => setUsername(e.target.value)} placeholder={tr('Username or email')} autoComplete="username" autoFocus required />
        <div className="relative">
          <Field icon={<Lock size={16} />} type={show ? 'text' : 'password'} value={password} onChange={(e) => setPassword(e.target.value)}
            placeholder={tr('Password')} autoComplete="current-password" required />
          <button type="button" onClick={() => setShow(!show)} aria-label={tr(show ? 'Hide password' : 'Show password')}
            className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-navy">
            {show ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
        {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
        <button disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white shadow transition hover:brightness-110 disabled:opacity-60">
          {busy && <Loader2 size={16} className="animate-spin" />} {tr('Sign in')}
        </button>
        <button type="button" onClick={() => setForgot(true)} className="block w-full text-center text-[12px] font-medium text-water-600 hover:underline">{tr('Forgot password?')}</button>
      </form>
      <div className="mt-5 border-t border-slate-100 pt-4">
        <p className="mb-2 text-center text-[11px] font-medium uppercase tracking-wide text-slate-400">{tr('For citizens')}</p>
        <div className="grid grid-cols-2 gap-2">
          <a href="/complaint/register" className="flex items-center justify-center gap-1.5 rounded-lg border border-water-400 bg-water-50 px-2 py-2.5 text-center text-[12px] font-semibold text-water-700 transition hover:bg-water-100">
            <ClipboardList size={14} /> {tr('Register a Complaint')}
          </a>
          <a href="/complaint/track" className="flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-2.5 text-center text-[12px] font-semibold text-slate-700 transition hover:bg-slate-50">
            <Search size={14} /> {tr('Track Complaint')}
          </a>
        </div>
      </div>
    </Shell>
  )
}

function ForgotPassword({ initial, onBack }: { initial: string; onBack: () => void }) {
  const [login, setLogin] = useState(initial.includes('@') ? initial : '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [sent, setSent] = useState('')
  const [enabled, setEnabled] = useState<boolean | null>(null)
  useEffect(() => { auth.forgotAvailable().then((r) => setEnabled(r.email_enabled)).catch(() => setEnabled(false)) }, [])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      setSent((await auth.forgot(login.trim())).message)
    } catch (x) {
      setErr((x as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      <h1 className="text-center text-sm font-semibold text-slate-600">{tr('Reset your password')}</h1>
      {enabled === false ? (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">{tr('Reset by e-mail is not set up on this server. Ask your administrator to reset your password.')}</p>
      ) : sent ? (
        <p className="flex gap-2 rounded-lg bg-emerald-50 px-3 py-2.5 text-xs text-emerald-800"><CheckCircle2 size={16} className="shrink-0" />{sent}</p>
      ) : (
        <>
          <p className="text-center text-xs text-slate-500">{tr('Enter the e-mail address of your account. We will send a link to choose a new password.')}</p>
          <Field icon={<Mail size={16} />} type="email" value={login} onChange={(e) => setLogin(e.target.value)} placeholder="you@example.com" autoComplete="email" autoFocus required />
          {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
          <button disabled={busy || enabled === null} className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white shadow transition hover:brightness-110 disabled:opacity-60">
            {busy && <Loader2 size={16} className="animate-spin" />} {tr('Send reset link')}
          </button>
        </>
      )}
      <button type="button" onClick={onBack} className="mx-auto flex items-center gap-1 text-[12px] text-slate-500 hover:text-navy"><ArrowLeft size={13} /> {tr('Back to sign in')}</button>
    </form>
  )
}

/** Opened from the e-mailed link: /reset-password?token=... */
export function ResetPassword() {
  const token = new URLSearchParams(window.location.search).get('token') ?? ''
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState(false)
  const toSignIn = () => { window.location.href = '/' }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (next !== again) return setErr(tr('The two passwords do not match'))
    setBusy(true)
    setErr('')
    try {
      await auth.reset(token, next)
      setDone(true)
    } catch (x) {
      setErr((x as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Shell>
      {done ? (
        <div className="space-y-3 text-center">
          <CheckCircle2 size={36} className="mx-auto text-emerald-600" />
          <p className="text-sm font-semibold text-ink">{tr('Password changed')}</p>
          <p className="text-xs text-slate-500">{tr('You were signed out everywhere. Sign in with your new password.')}</p>
          <button type="button" onClick={toSignIn} className="w-full rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white">{tr('Go to sign in')}</button>
        </div>
      ) : !token ? (
        <div className="space-y-3 text-center">
          <p className="text-sm text-slate-600">This link is incomplete. Open the link from the e-mail again, or ask for a new one.</p>
          <button type="button" onClick={toSignIn} className="text-[12px] text-water-600 hover:underline">Back to sign in</button>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          <h1 className="text-center text-sm font-semibold text-slate-600">{tr('Choose a new password')}</h1>
          <div className="relative">
            <Field icon={<Lock size={16} />} type={show ? 'text' : 'password'} value={next} onChange={(e) => setNext(e.target.value)} placeholder={tr('New password')} autoComplete="new-password" autoFocus required />
            <button type="button" onClick={() => setShow(!show)} aria-label={tr(show ? 'Hide password' : 'Show password')} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-navy">
              {show ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
          <Field icon={<Lock size={16} />} type={show ? 'text' : 'password'} value={again} onChange={(e) => setAgain(e.target.value)} placeholder={tr('New password again')} autoComplete="new-password" required />
          <p className="text-[11px] text-slate-400">{tr('At least 8 characters, mixing letters with numbers or symbols.')}</p>
          {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</p>}
          <button disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-water-600 to-navy py-2.5 text-sm font-semibold text-white shadow transition hover:brightness-110 disabled:opacity-60">
            {busy && <Loader2 size={16} className="animate-spin" />} {tr('Save new password')}
          </button>
          <button type="button" onClick={toSignIn} className="mx-auto flex items-center gap-1 text-[12px] text-slate-500 hover:text-navy"><ArrowLeft size={13} /> {tr('Back to sign in')}</button>
        </form>
      )}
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
