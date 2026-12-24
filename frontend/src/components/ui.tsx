import type { ReactNode } from 'react'
import type { Freshness } from '../hooks'
import { tr, trNode } from '../i18n'

export function PageHeader({ title, subtitle, children }: { title: ReactNode; subtitle?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{trNode(title)}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{trNode(subtitle)}</p>}
      </div>
      {children}
    </div>
  )
}

/** Marks prototype sample data so it is never read as a measurement. */
export function SampleChip({ all = false, dark = false }: { all?: boolean; dark?: boolean }) {
  return (
    <span title={all ? 'All values on this device are prototype sample data' : 'Some tags show prototype sample data'}
      className={`inline-flex items-center rounded px-1.5 py-px font-sans text-[10px] font-semibold uppercase tracking-wide ${dark ? 'bg-white/15 text-white' : 'bg-violet-50 text-violet-600 ring-1 ring-inset ring-violet-200'}`}>
      {all ? 'sample' : 'part sample'}
    </span>
  )
}

export function Card({ title, action, children, className = '' }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm ${className}`}>
      {(title || action) && (
        <div className="flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/70 px-5 py-2.5">
          {title && <h2 className="flex items-center gap-2 text-[12px] font-semibold uppercase tracking-wider text-slate-500"><span className="h-3 w-[3px] rounded bg-water-400" />{trNode(title)}</h2>}
          {action}
        </div>
      )}
      <div className="p-5">{children}</div>
    </section>
  )
}

export function Kpi({ icon, label, value, hint, tone = 'default' }: { icon?: ReactNode; label: string; value: ReactNode; hint?: ReactNode; tone?: 'default' | 'good' | 'warn' | 'bad' }) {
  const t = {
    default: { text: 'text-water-600', pill: 'bg-water-400 text-navy' },
    good: { text: 'text-emerald-600', pill: 'bg-emerald-500 text-white' },
    warn: { text: 'text-amber-600', pill: 'bg-amber-500 text-white' },
    bad: { text: 'text-red-600', pill: 'bg-red-500 text-white' },
  }[tone]
  return (
    <div className="group rounded-lg border border-slate-200 bg-white p-4 shadow-sm transition duration-300 hover:-translate-y-0.5 hover:shadow-md">
      <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${t.pill}`}>
        {icon}
        {tr(label)}
      </span>
      <div className={`mt-3 text-[34px] font-light leading-none tabular-nums ${t.text}`}>{value}</div>
      {hint && <div className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-500">{trNode(hint)}</div>}
    </div>
  )
}

const STATUS_STYLE: Record<string, string> = {
  active: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  ok: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  live: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  on: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  stale: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  delayed: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  degraded: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  offline: 'bg-red-50 text-red-700 ring-red-600/20',
  inactive: 'bg-red-50 text-red-700 ring-red-600/20',
  on_track: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  met: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  due_soon: 'bg-amber-50 text-amber-700 ring-amber-600/20',
  overdue: 'bg-orange-50 text-orange-700 ring-orange-600/20',
  breached: 'bg-red-600 text-white ring-red-700/30',
  off: 'bg-slate-100 text-slate-600 ring-slate-500/20',
  pending_mapping: 'bg-slate-100 text-slate-600 ring-slate-500/20',
  none: 'bg-slate-100 text-slate-600 ring-slate-500/20',
}

export function Badge({ status, label }: { status: string; label?: string }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${STATUS_STYLE[status] ?? STATUS_STYLE.none}`}>
      {label ?? status.replace('_', ' ')}
    </span>
  )
}

const DOT: Record<Freshness, string> = {
  live: 'bg-emerald-500',
  delayed: 'bg-amber-500',
  offline: 'bg-red-500',
  none: 'bg-slate-300',
}

export function FreshDot({ f, pulse = true }: { f: Freshness; pulse?: boolean }) {
  return (
    <span className="relative inline-flex h-2.5 w-2.5" title={f}>
      {pulse && f === 'live' && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
      <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${DOT[f]}`} />
    </span>
  )
}

export function Notice({ kind = 'info', children }: { kind?: 'info' | 'error' | 'warn'; children: ReactNode }) {
  const style = {
    error: 'border-red-200 bg-red-50 text-red-800',
    warn: 'border-amber-200 bg-amber-50 text-amber-800',
    info: 'border-water-100 bg-water-50 text-water-700',
  }[kind]
  return <div className={`rounded-xl border px-4 py-3 text-sm ${style}`}>{children}</div>
}

/** Placeholder while data loads: shimmering skeleton rows that fade in, so short loads don't flash. */
export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="animate-delayed-in flex h-full min-h-[120px] flex-col justify-center gap-3 px-2 py-8">
      {[92, 76, 84, 58].map((w, i) => (
        <div key={i} className="skeleton h-3 rounded-full" style={{ width: `${w}%`, animationDelay: `${i * 120}ms` }} />
      ))}
      <span className="mt-1 flex items-center gap-2 text-xs text-slate-400">
        <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-200 border-t-water-500" />
        {tr(label)}
      </span>
    </div>
  )
}

/** Chart-shaped skeleton: grid lines and a shimmering wave where the chart will appear. */
export function ChartSkeleton({ height = 260 }: { height?: number }) {
  return (
    <div role="status" aria-label={tr('Loading…')} className="animate-delayed-in relative overflow-hidden rounded-lg" style={{ height }}>
      <div className="absolute inset-0 flex flex-col justify-between py-3">
        {[0, 1, 2, 3, 4].map((i) => <div key={i} className="h-px bg-slate-100" />)}
      </div>
      <svg className="absolute inset-x-0 bottom-0 h-3/4 w-full" viewBox="0 0 400 100" preserveAspectRatio="none" aria-hidden="true">
        <path d="M0 80 C40 70 60 40 100 50 S160 85 200 60 S260 20 300 35 S360 70 400 45 V100 H0Z" className="fill-slate-100" />
      </svg>
      <div className="skeleton-sweep absolute inset-0" />
    </div>
  )
}

/** Vertical tank graphic: fill = value / max. */
export function Tank({ value, max, warn = false }: { value: number | null; max: number | null; warn?: boolean }) {
  const pct = value === null || !max ? 0 : Math.max(0, Math.min(100, (value / max) * 100))
  return (
    <div className="relative h-14 w-9 shrink-0 overflow-hidden rounded-md border-2 border-slate-300 bg-slate-50">
      <div
        className={`absolute inset-x-0 bottom-0 transition-all duration-700 ${warn ? 'bg-red-400/80' : 'bg-gradient-to-t from-water-600 to-water-500/70'}`}
        style={{ height: `${pct}%` }}
      />
    </div>
  )
}
