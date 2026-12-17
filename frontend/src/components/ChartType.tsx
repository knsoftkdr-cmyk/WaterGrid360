// Chart-type picker shared by the trend charts: the user picks how a series is drawn
// (area, line, bar, share), and the choice is remembered per chart in localStorage.
import { AreaChart as AreaIcon, BarChart3, ChartLine, ChartPie, Layers } from 'lucide-react'
import { useState, type ReactElement } from 'react'
import { Area, Bar, Line } from 'recharts'
import { tr } from '../i18n'

export type ChartKind = 'stacked' | 'area' | 'line' | 'bar' | 'share'

const META: Record<ChartKind, { label: string; icon: ReactElement }> = {
  stacked: { label: 'Stacked', icon: <Layers size={15} /> },
  area: { label: 'Area', icon: <AreaIcon size={15} /> },
  line: { label: 'Line', icon: <ChartLine size={15} /> },
  bar: { label: 'Bar', icon: <BarChart3 size={15} /> },
  share: { label: 'Share', icon: <ChartPie size={15} /> },
}

/** Remembered chart type for one chart (key) out of the allowed options. */
export function useChartKind(key: string, options: ChartKind[]) {
  const storage = 'wg.chart.' + key
  const [kind, setKind] = useState<ChartKind>(() => {
    const saved = localStorage.getItem(storage) as ChartKind | null
    return saved && options.includes(saved) ? saved : options[0]
  })
  const set = (k: ChartKind) => { setKind(k); localStorage.setItem(storage, k) }
  return [kind, set] as const
}

export function ChartTypePicker({ value, options, onChange }: { value: ChartKind; options: ChartKind[]; onChange: (k: ChartKind) => void }) {
  return (
    <div role="radiogroup" aria-label={tr('Chart type')} className="inline-flex rounded-lg bg-slate-100 p-0.5">
      {options.map((k) => (
        <button key={k} type="button" role="radio" aria-checked={value === k} title={tr(META[k].label)} onClick={() => onChange(k)}
          className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold transition-all duration-200 ${value === k ? 'bg-white text-water-700 shadow-sm' : 'text-slate-500 hover:text-ink'}`}>
          {META[k].icon}<span className="hidden sm:inline">{tr(META[k].label)}</span>
        </button>
      ))}
    </div>
  )
}

/** Points per bar for a bar chart that stays readable (about `target` bars). */
export function bucketRows<R extends { t: number }>(rows: R[], keys: string[], target = 48): R[] {
  if (rows.length <= target) return rows
  const t0 = rows[0].t
  const span = rows[rows.length - 1].t - t0 || 1
  const step = niceStep(span / target)
  const out: R[] = []
  let cur: { t: number; sum: Record<string, number>; n: Record<string, number> } | null = null
  const flush = () => {
    if (!cur) return
    const row = { t: cur.t } as Record<string, number | null>
    keys.forEach((k) => { row[k] = cur!.n[k] ? cur!.sum[k] / cur!.n[k] : null })
    out.push(row as R)
  }
  for (const r of rows) {
    const b = Math.floor(r.t / step) * step
    if (!cur || cur.t !== b) { flush(); cur = { t: b, sum: {}, n: {} } }
    for (const k of keys) {
      const v = (r as Record<string, unknown>)[k]
      if (typeof v === 'number') { cur.sum[k] = (cur.sum[k] ?? 0) + v; cur.n[k] = (cur.n[k] ?? 0) + 1 }
    }
  }
  flush()
  return out
}

const STEPS = [60, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400].map((s) => s * 1000)
const niceStep = (ms: number) => STEPS.find((s) => s >= ms) ?? Math.ceil(ms / 86400000) * 86400000

/** One series drawn in the chosen style; use inside a recharts ComposedChart. */
export function seriesFor(kind: ChartKind, o: { dataKey: string; color: string; yAxisId?: string; hide?: boolean; gradientId?: string; name?: string; stack?: boolean }) {
  const common = { dataKey: o.dataKey, name: o.name, yAxisId: o.yAxisId ?? 0, hide: o.hide, isAnimationActive: true, animationDuration: 700 }
  if (kind === 'bar' || kind === 'share') return <Bar key={o.dataKey} {...common} stackId={o.stack ? '1' : undefined} fill={o.color} radius={o.stack ? 0 : [3, 3, 0, 0]} maxBarSize={18} />
  // Readings are stored change-only (a value holds until the next change), so lines and areas are drawn as steps.
  if (kind === 'line') return <Line key={o.dataKey} {...common} type="stepAfter" stroke={o.color} strokeWidth={2} dot={false} connectNulls={false} activeDot={{ r: 4, strokeWidth: 2, stroke: '#fff' }} />
  return <Area key={o.dataKey} {...common} type="stepAfter" stackId={kind === 'stacked' ? '1' : undefined} stroke={o.color} strokeWidth={2}
    fill={o.gradientId ? `url(#${o.gradientId})` : o.color} fillOpacity={o.gradientId ? 1 : 0.15} connectNulls={false} />
}
