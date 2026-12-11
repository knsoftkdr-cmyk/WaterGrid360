// SVG building blocks for process schematics (WTP, IPS): pipes with moving water, pumps whose
// impellers spin while running, tanks with a live level and a wave, and SCADA-style readouts.
import { useId, type ReactNode } from 'react'
import { api, type LatestRow } from '../api'
import { fmtNum, useLoad } from '../hooks'

export const WATER = '#60C1E5'
export const DEEP = '#005A9C'
export const NAVY = '#1B365D'

/** Latest value of every tag, indexed by device and tag code. */
export function useLatestIndex(refreshMs = 60_000) {
  const res = useLoad(api.latest, 'latest', refreshMs)
  const map = new Map<string, LatestRow>()
  for (const r of res.data ?? []) map.set(`${r.device_code}|${r.tag_code}`, r)
  const row = (device: string, tag: string) => map.get(`${device}|${tag}`)
  const val = (device: string, tag: string) => row(device, tag)?.value ?? null
  return { loading: res.loading, error: res.error, rows: res.data ?? [], row, val }
}

export type PumpState = 'run' | 'stop' | 'trip' | 'none'

export function pumpState(val: (d: string, t: string) => number | null, device: string, n: number): PumpState {
  if (val(device, `P${n}_TRIP`)) return 'trip'
  const s = val(device, `P${n}_STATUS`)
  return s === null ? 'none' : s ? 'run' : 'stop'
}

export const PUMP_COLOR: Record<PumpState, string> = { run: '#10b981', stop: '#94a3b8', trip: '#ef4444', none: '#cbd5e1' }
export const PUMP_WORD: Record<PumpState, string> = { run: 'Running', stop: 'Stopped', trip: 'Tripped', none: 'No signal' }

/** A pipe: grey jacket, water fill, and white dashes that move while water flows. */
export function Pipe({ d, flowing, full = flowing, w = 9 }: { d: string; flowing: boolean; full?: boolean; w?: number }) {
  return (
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} stroke="#94a3b8" strokeWidth={w + 4} />
      <path d={d} stroke={full ? WATER : '#e2e8f0'} strokeWidth={w} style={{ transition: 'stroke 0.6s' }} />
      {flowing && <path d={d} stroke="#ffffff" strokeOpacity={0.9} strokeWidth={Math.max(2, w / 2.8)} className="pipe-water" />}
    </g>
  )
}

/** Centrifugal pump symbol. Impeller spins and a halo pulses while running. */
export function PumpSym({ x, y, r = 20, state, label, sub, onClick }: {
  x: number; y: number; r?: number; state: PumpState; label: string; sub?: string; onClick?: () => void
}) {
  const c = PUMP_COLOR[state]
  return (
    <g transform={`translate(${x} ${y})`} onClick={onClick} className={onClick ? 'cursor-pointer' : undefined}>
      <title>{`${label}: ${PUMP_WORD[state]}`}</title>
      {state === 'run' && (
        <circle r={r} fill="none" stroke={c} strokeWidth={2}>
          <animate attributeName="r" values={`${r};${r + 11}`} dur="1.8s" repeatCount="indefinite" />
          <animate attributeName="opacity" values="0.7;0" dur="1.8s" repeatCount="indefinite" />
        </circle>
      )}
      {state === 'trip' && (
        <circle r={r + 5} fill="#ef4444" opacity={0.15}>
          <animate attributeName="opacity" values="0.35;0.05;0.35" dur="0.9s" repeatCount="indefinite" />
        </circle>
      )}
      <circle r={r} fill="#fff" stroke={c} strokeWidth={4} />
      <g>
        {state === 'run' && <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="0.8s" repeatCount="indefinite" />}
        {[0, 120, 240].map((a) => (
          <path key={a} d={`M0 0 Q ${r * 0.45} ${-r * 0.2} ${r * 0.6} ${-r * 0.62}`} transform={`rotate(${a})`} stroke={c} strokeWidth={3.5} fill="none" strokeLinecap="round" />
        ))}
        <circle r={r * 0.2} fill={c} />
      </g>
      <text y={r + 15} textAnchor="middle" className="fill-ink text-[12px] font-bold">{label}</text>
      {sub && <text y={r + 28} textAnchor="middle" className="fill-slate-500 text-[10.5px]">{sub}</text>}
    </g>
  )
}

function wavePath(len: number) {
  let d = 'M0 6'
  for (let x = 0; x < len; x += 30) d += ` Q ${x + 7.5} 0 ${x + 15} 6 T ${x + 30} 6`
  return `${d} L ${len} 16 L 0 16 Z`
}

/** Tank with a live level, a moving surface wave and the value written on it. */
export function TankSym({ x, y, w, h, value, max, label, unit = 'm', onClick }: {
  x: number; y: number; w: number; h: number; value: number | null; max: number | null; label: string; unit?: string; onClick?: () => void
}) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const pct = value === null || !max ? 0 : Math.max(0, Math.min(1, value / max))
  const wh = h * pct
  return (
    <g onClick={onClick} className={onClick ? 'cursor-pointer' : undefined}>
      <title>{`${label}: ${fmtNum(value, unit)}${max ? ` of ${max} ${unit}` : ''}`}</title>
      <defs>
        <clipPath id={`c${id}`}><rect x={x} y={y} width={w} height={h} rx={8} /></clipPath>
        <linearGradient id={`g${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={WATER} />
          <stop offset="1" stopColor={DEEP} />
        </linearGradient>
      </defs>
      <rect x={x} y={y} width={w} height={h} rx={8} fill="#f1f5f9" />
      <g clipPath={`url(#c${id})`}>
        <rect x={x} y={y + h - wh} width={w} height={wh + 1} fill={`url(#g${id})`} style={{ transition: 'all 1.2s ease-out' }} />
        {pct > 0 && (
          <g transform={`translate(${x} ${y + h - wh - 6})`}>
            <path className="svg-wave" d={wavePath(w + 90)} fill={WATER} opacity={0.75} />
          </g>
        )}
        {pct > 0.05 && [0.25, 0.55, 0.8].map((f, i) => (
          <circle key={f} cx={x + w * f} cy={y + h - 6} r={2.2} fill="#fff" className="bubble" style={{ animationDelay: `${i * 0.7}s` }} />
        ))}
      </g>
      <rect x={x} y={y} width={w} height={h} rx={8} fill="none" stroke={NAVY} strokeWidth={2.5} />
      {[0.25, 0.5, 0.75].map((f) => <line key={f} x1={x + w - 10} x2={x + w} y1={y + h * f} y2={y + h * f} stroke={NAVY} strokeOpacity={0.35} />)}
      <text x={x + w / 2} y={y - 9} textAnchor="middle" className="fill-ink text-[12px] font-semibold">{label}</text>
      <rect x={x + w / 2 - 38} y={y + h / 2 - 17} width={76} height={34} rx={6} fill="#ffffff" fillOpacity={0.88} />
      <text x={x + w / 2} y={y + h / 2 - 1} textAnchor="middle" className="fill-ink text-[14px] font-bold">{fmtNum(value, unit)}</text>
      <text x={x + w / 2} y={y + h / 2 + 12} textAnchor="middle" className="fill-slate-500 text-[10px]">{max ? `${Math.round(pct * 100)}% full` : 'level'}</text>
    </g>
  )
}

/** SCADA readout box: small caption, bold value. */
export function Readout({ x, y, label, value, unit, w = 116, tone = 'default', onClick }: {
  x: number; y: number; label: string; value: number | null; unit?: string | null; w?: number; tone?: 'default' | 'bad' | 'good'; onClick?: () => void
}) {
  const stroke = tone === 'bad' ? '#fca5a5' : tone === 'good' ? '#a7f3d0' : '#bfe6f4'
  return (
    <g onClick={onClick} className={onClick ? 'cursor-pointer' : undefined}>
      <rect x={x - w / 2} y={y} width={w} height={38} rx={7} fill="#fff" stroke={stroke} strokeWidth={1.5} />
      <rect x={x - w / 2} y={y} width={4} height={38} rx={2} fill={tone === 'bad' ? '#ef4444' : tone === 'good' ? '#10b981' : WATER} />
      <text x={x - w / 2 + 11} y={y + 14} className="fill-slate-500 text-[9.5px] font-semibold uppercase tracking-wide">{label}</text>
      <text x={x - w / 2 + 11} y={y + 31} className={`text-[14px] font-bold ${tone === 'bad' ? 'fill-red-600' : 'fill-ink'}`}>{fmtNum(value, unit)}</text>
    </g>
  )
}

/** Inline flow transmitter symbol on a pipe. */
export function MeterSym({ x, y, label = 'FT', onClick }: { x: number; y: number; label?: string; onClick?: () => void }) {
  return (
    <g onClick={onClick} className={onClick ? 'cursor-pointer' : undefined}>
      <circle cx={x} cy={y} r={14} fill="#fff" stroke={NAVY} strokeWidth={2.5} />
      <text x={x} y={y + 4} textAnchor="middle" className="fill-ink text-[10px] font-bold">{label}</text>
    </g>
  )
}

export function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
      {(['run', 'stop', 'trip', 'none'] as PumpState[]).map((s) => (
        <span key={s} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: PUMP_COLOR[s] }} />{PUMP_WORD[s]}</span>
      ))}
      <span className="flex items-center gap-1.5"><span className="pipe-flow h-2 w-6 animate-flow rounded bg-water-400" />Water moving</span>
    </div>
  )
}

/** Card frame for a schematic: scrolls sideways on narrow screens instead of shrinking text. */
export function SchematicFrame({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-gradient-to-r from-slate-50 to-white px-5 py-3">
        <div className="flex items-center gap-2 text-[12px] font-semibold uppercase tracking-wider text-ink"><span className="h-3.5 w-1 rounded bg-water-400" />{title}</div>
        {action}
      </div>
      <div className="overflow-x-auto bg-[radial-gradient(circle,#e2e8f0_1px,transparent_1px)] [background-size:22px_22px] p-3">{children}</div>
    </div>
  )
}
