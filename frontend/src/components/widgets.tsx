// Animated instrument widgets for device dashboards (Mirrant-style, read-only).
import { Fan, Power } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { fmtNum } from '../hooks'

/** Tween a number towards its new value (ease-out), so readings "count" into place. */
export function useAnimatedNumber(target: number | null, ms = 900): number | null {
  const [value, setValue] = useState<number | null>(target === null ? null : 0)
  const from = useRef(0)
  useEffect(() => {
    if (target === null) {
      setValue(null)
      return
    }
    const start = performance.now()
    const begin = from.current
    let raf = 0
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / ms)
      const eased = 1 - Math.pow(1 - p, 3)
      const v = begin + (target - begin) * eased
      setValue(v)
      if (p < 1) raf = requestAnimationFrame(tick)
      else from.current = target
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [target, ms])
  return value
}

export function AnimatedValue({ value, unit, className = '' }: { value: number | null; unit?: string | null; className?: string }) {
  const v = useAnimatedNumber(value)
  return (
    <span className={`tabular-nums ${className}`}>
      {v === null ? '—' : fmtNum(v)}
      {unit && v !== null && <span className="ml-1 text-[0.55em] font-medium text-slate-400">{unit}</span>}
    </span>
  )
}

/** Semi-circular gauge with an animated arc. Turns red outside the expected range. */
export function Gauge({ value, min = 0, max, unit, label, size = 168 }: { value: number | null; min?: number | null; max: number | null; unit?: string | null; label?: string; size?: number }) {
  const lo = min ?? 0
  const hi = max ?? Math.max(1, (value ?? 0) * 1.25)
  const bad = value !== null && (value > hi || value < lo)
  const frac = value === null ? 0 : Math.max(0, Math.min(1, (value - lo) / (hi - lo || 1)))
  const r = 64
  const len = Math.PI * r
  const [shown, setShown] = useState(0)
  useEffect(() => {
    const id = requestAnimationFrame(() => setShown(frac))
    return () => cancelAnimationFrame(id)
  }, [frac])
  const color = bad ? '#dc2626' : frac > 0.85 ? '#d97706' : '#1d7fd8'
  return (
    <div className="flex flex-col items-center" style={{ width: size }}>
      <svg viewBox="0 0 160 92" width={size} height={size * 0.575}>
        <path d="M16 84 A64 64 0 0 1 144 84" fill="none" stroke="#e2e8f0" strokeWidth="12" strokeLinecap="round" />
        <path
          d="M16 84 A64 64 0 0 1 144 84"
          fill="none"
          stroke={color}
          strokeWidth="12"
          strokeLinecap="round"
          strokeDasharray={len}
          strokeDashoffset={len * (1 - shown)}
          style={{ transition: 'stroke-dashoffset 1s cubic-bezier(.2,.7,.2,1), stroke .3s' }}
        />
        <text x="16" y="91" fontSize="8" fill="#94a3b8" textAnchor="middle">{fmtNum(lo)}</text>
        <text x="144" y="91" fontSize="8" fill="#94a3b8" textAnchor="middle">{fmtNum(hi)}</text>
      </svg>
      <div className={`-mt-9 text-2xl font-semibold ${bad ? 'text-red-600' : 'text-ink'}`}>
        <AnimatedValue value={value} unit={unit} />
      </div>
      {label && <div className="mt-1 text-center text-xs text-slate-500">{label}</div>}
    </div>
  )
}

/** Tank with an animated water surface. */
export function TankWidget({ value, max, unit = 'm', label, height = 150 }: { value: number | null; max: number | null; unit?: string | null; label?: string; height?: number }) {
  const hi = max
  const bad = value !== null && (value < 0 || (hi !== null && value > hi))
  const pct = value === null || hi === null ? 0 : Math.max(0, Math.min(100, (value / hi) * 100))
  const [shown, setShown] = useState(0)
  useEffect(() => {
    const id = requestAnimationFrame(() => setShown(pct))
    return () => cancelAnimationFrame(id)
  }, [pct])
  return (
    <div className="flex items-end gap-4">
      <div className="relative w-24 overflow-hidden rounded-b-2xl rounded-t-md border-[3px] border-slate-300 bg-slate-50 shadow-inner" style={{ height }}>
        <div className="absolute inset-x-0 bottom-0 transition-[height] duration-[1200ms] ease-out" style={{ height: `${shown}%` }}>
          <svg className="absolute -top-2.5 left-0 h-3 w-[200%] animate-wave" viewBox="0 0 200 12" preserveAspectRatio="none">
            <path d="M0 6 Q12.5 0 25 6 T50 6 T75 6 T100 6 T125 6 T150 6 T175 6 T200 6 V12 H0 Z" fill={bad ? '#f87171' : '#60C1E5'} />
          </svg>
          <div className={`h-full w-full ${bad ? 'bg-gradient-to-b from-red-400 to-red-500' : 'bg-gradient-to-b from-[#60C1E5] to-water-600'}`} />
        </div>
        {[25, 50, 75].map((m) => (
          <div key={m} className="absolute left-0 h-px w-2 bg-slate-400/60" style={{ bottom: `${m}%` }} />
        ))}
      </div>
      <div>
        <div className={`text-3xl font-semibold ${bad ? 'text-red-600' : 'text-ink'}`}><AnimatedValue value={value} unit={unit} /></div>
                <div className="text-xs text-slate-500">{label ?? 'Level'} · {value === null ? 'no data' : hi === null ? 'tank height unknown' : `${Math.round(pct)}% of ${fmtNum(hi)} ${unit ?? ''}`}</div>
        {bad && <div className="mt-1 text-xs font-semibold text-red-600">Outside tank depth: check sensor scaling</div>}
      </div>
    </div>
  )
}

/** Pump with a spinning impeller while running. */
export function PumpWidget({ label, running, runHours, todayHours }: { label: string; running: boolean | null; runHours?: number | null; todayHours?: number | null }) {
  return (
    <div className={`rounded-2xl border p-4 transition ${running ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-white'}`}>
      <div className="flex items-center gap-3">
        <span className={`flex h-12 w-12 items-center justify-center rounded-full ${running ? 'animate-glow bg-emerald-500 text-white' : running === null ? 'bg-slate-100 text-slate-300' : 'bg-slate-200 text-slate-500'}`}>
          <Fan size={26} className={running ? 'animate-spin-slow' : ''} />
        </span>
        <div>
          <div className="font-medium">{label}</div>
          <div className={`text-xs font-bold tracking-wide ${running ? 'text-emerald-600' : 'text-slate-500'}`}>
            {running === null ? 'NO SIGNAL' : running ? 'RUNNING' : 'STOPPED'}
          </div>
        </div>
      </div>
      {(runHours !== undefined || todayHours !== undefined) && (
        <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-lg bg-white/70 p-2 ring-1 ring-slate-100">
            <div className="text-slate-500">Run hours</div>
            <div className="text-sm font-semibold"><AnimatedValue value={runHours ?? null} unit="h" /></div>
          </div>
          <div className="rounded-lg bg-white/70 p-2 ring-1 ring-slate-100">
            <div className="text-slate-500">Today</div>
            <div className="text-sm font-semibold"><AnimatedValue value={todayHours ?? null} unit="h" /></div>
          </div>
        </div>
      )}
    </div>
  )
}

/** Horizontal pipe; stripes move while water flows. */
export function FlowPipe({ value, unit = 'm3/h', label }: { value: number | null; unit?: string | null; label?: string }) {
  const flowing = (value ?? 0) > 0.5
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between">
        <span className="text-xs text-slate-500">{label ?? 'Flow rate'}</span>
        <span className="text-2xl font-semibold"><AnimatedValue value={value} unit={unit} /></span>
      </div>
      <div className="relative h-4 overflow-hidden rounded-full bg-slate-200 ring-1 ring-inset ring-slate-300/60">
        <div className={`absolute inset-0 rounded-full transition-opacity duration-500 ${flowing ? 'opacity-100' : 'opacity-0'} bg-gradient-to-r from-water-500 to-[#60C1E5]`}>
          <div className="pipe-flow h-full w-full animate-flow" />
        </div>
      </div>
      <div className="mt-1 text-[11px] text-slate-400">{value === null ? 'no data' : flowing ? 'water flowing' : 'no flow'}</div>
    </div>
  )
}

/** Big counter tile (totaliser, kWh). */
export function CounterTile({ label, value, unit, sub }: { label: string; value: number | null; unit?: string | null; sub?: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-gradient-to-br from-white to-slate-50 p-4">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold"><AnimatedValue value={value} unit={unit} /></div>
      {sub && <div className="mt-0.5 text-[11px] text-slate-400">{sub}</div>}
    </div>
  )
}

/** Digital input lamp. */
export function Lamp({ label, on }: { label: string; on: boolean | null }) {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
      <span className={`flex h-8 w-8 items-center justify-center rounded-full ${on ? 'animate-glow bg-emerald-500 text-white' : on === null ? 'bg-slate-100 text-slate-300' : 'bg-slate-200 text-slate-500'}`}>
        <Power size={15} />
      </span>
      <div>
        <div className="text-sm font-medium">{label}</div>
        <div className="text-[11px] font-semibold text-slate-500">{on === null ? 'no signal' : on ? 'ON' : 'OFF'}</div>
      </div>
    </div>
  )
}
