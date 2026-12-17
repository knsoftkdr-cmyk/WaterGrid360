import { useMemo, useState } from 'react'
import { CartesianGrid, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { bucketRows, ChartTypePicker, seriesFor, useChartKind, type ChartKind } from './ChartType'
import { api } from '../api'
import { fmtNum, formatIST, useLoad } from '../hooks'
import { ChartSkeleton, Notice } from './ui'

export const RANGES = [
  { label: '6H', hours: 6 },
  { label: '24H', hours: 24 },
  { label: '7D', hours: 24 * 7 },
  { label: '30D', hours: 24 * 30 },
  { label: '60D', hours: 24 * 60 },
]

const SINGLE_KINDS: ChartKind[] = ['area', 'line', 'bar']

function tickFormat(hours: number) {
  return (ms: number) =>
    new Date(ms).toLocaleString('en-IN', {
      timeZone: 'Asia/Kolkata',
      ...(hours <= 24 ? { hour: '2-digit', minute: '2-digit' } : { day: '2-digit', month: 'short' }),
    })
}

export function TrendChart({ deviceCode, tagCode, height = 280 }: { deviceCode: string; tagCode: string; height?: number }) {
  const [hours, setHours] = useState(24)
  const [kind, setKind] = useChartKind('single', SINGLE_KINDS)
  const series = useLoad(() => api.series(deviceCode, tagCode, hours), `${deviceCode}/${tagCode}/${hours}`)
  const s = series.data

  const data = useMemo(() => {
    if (!s) return []
    const pts = s.points.filter((p) => p.v !== null).map((p) => ({ t: new Date(p.t).getTime(), v: p.v as number }))
    // Storage is change-only: extend the last value to the last known reading time.
    if (pts.length && s.tag.last_ts) {
      const last = Math.min(new Date(s.tag.last_ts).getTime(), new Date(s.end).getTime())
      if (last > pts[pts.length - 1].t) pts.push({ t: last, v: pts[pts.length - 1].v })
    }
    return pts
  }, [s])

  const shown = useMemo(() => (kind === 'bar' ? bucketRows(data, ['v'], 60) : data), [data, kind])

  const stats = useMemo(() => {
    if (!data.length) return null
    const vs = data.map((d) => d.v)
    return { min: Math.min(...vs), max: Math.max(...vs), last: vs[vs.length - 1] }
  }, [data])

  const unit = s?.tag.unit ?? ''
  const isState = s?.tag.kind === 'state' || s?.tag.kind === 'digital'

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-slate-500">
          {stats && !isState && (
            <>
              <span>Min <b className="font-semibold text-ink tabular-nums">{fmtNum(stats.min, unit)}</b></span>
              <span>Max <b className="font-semibold text-ink tabular-nums">{fmtNum(stats.max, unit)}</b></span>
            </>
          )}
          {s?.bucket_seconds && <span>Showing last value per {Math.round(s.bucket_seconds / 60)} min</span>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
        <ChartTypePicker value={kind} options={SINGLE_KINDS} onChange={setKind} />
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5">
          {RANGES.map((r) => (
            <button
              key={r.label}
              type="button"
              onClick={() => setHours(r.hours)}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${hours === r.hours ? 'bg-white text-water-700 shadow-sm' : 'text-slate-500 hover:text-ink'}`}
            >
              {r.label}
            </button>
          ))}
        </div>
        </div>
      </div>
      {series.loading && !s ? (
        <ChartSkeleton height={height} />
      ) : series.error ? (
        <Notice kind="error">{series.error}</Notice>
      ) : !data.length ? (
        <div style={{ height }} className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 text-sm text-slate-500">
          No readings in this period.
          {s?.tag.last_ts && <span className="mt-1 text-xs">Last reading: {formatIST(s.tag.last_ts)}</span>}
        </div>
      ) : (
        <div key={kind} style={{ height }} className={`animate-chart-in ${series.loading ? 'loading-dim' : ''}`}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={shown} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <defs>
                <linearGradient id="fillWater" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#1d7fd8" stopOpacity={0.28} />
                  <stop offset="100%" stopColor="#1d7fd8" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="t"
                type="number"
                scale="time"
                domain={['dataMin', 'dataMax']}
                tickFormatter={tickFormat(hours)}
                tick={{ fontSize: 11, fill: '#64748b' }}
                tickLine={false}
                axisLine={{ stroke: '#e2e8f0' }}
                minTickGap={40}
                padding={kind === 'bar' ? { left: 12, right: 12 } : undefined}
              />
              <YAxis
                width={56}
                tick={{ fontSize: 11, fill: '#64748b' }}
                tickLine={false}
                axisLine={false}
                domain={isState ? [0, 1] : ['auto', 'auto']}
                ticks={isState ? [0, 1] : undefined}
                tickFormatter={(v: number) => (isState ? (v ? 'ON' : 'OFF') : fmtNum(v))}
              />
              <Tooltip
                labelFormatter={(ms) => formatIST(new Date(Number(ms)).toISOString())}
                formatter={(v) => [isState ? (Number(v) ? 'ON' : 'OFF') : fmtNum(Number(v), unit), s?.tag.name]}
                contentStyle={{ borderRadius: 10, border: '1px solid #e2e8f0', fontSize: 12 }}
              />
              {!isState && s?.tag.range_max !== null && s?.tag.range_max !== undefined && stats && stats.max > s.tag.range_max && (
                <ReferenceLine y={s.tag.range_max} stroke="#dc2626" strokeDasharray="4 4" label={{ value: 'expected max', fontSize: 10, fill: '#dc2626', position: 'insideTopRight' }} />
              )}
              {seriesFor(kind, { dataKey: 'v', color: '#1566b5', gradientId: 'fillWater', name: s?.tag.name })}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
