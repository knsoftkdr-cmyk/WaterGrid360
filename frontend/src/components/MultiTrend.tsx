// Interactive trend explorer: up to four tags on one time axis, hover tooltip, brush zoom,
// one Y axis per unit, click-to-hide legend and per-series statistics.
import { Download, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Brush, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, download, qa, type DateRange, type Series, type TagRow } from '../api'
import { fmtNum, formatIST, useLoad } from '../hooks'
import { RANGES } from './TrendChart'
import { Loading, Notice } from './ui'

export const SERIES_COLORS = ['#005A9C', '#f59e0b', '#10b981', '#e11d48']
export const MAX_SERIES = 4

type Row = { t: number } & Record<string, number | null>

function merge(list: Series[]): Row[] {
  // Change-only storage: a value holds until the next change, so forward-fill on the union of timestamps.
  const pts = list.map((s) => s.points.filter((p) => p.v !== null).map((p) => [new Date(p.t).getTime(), p.v as number, p.q ?? 0] as const))
  const times = [...new Set(pts.flatMap((p) => p.map(([t]) => t)))].sort((a, b) => a - b)
  const end = list.length ? new Date(list[0].end).getTime() : 0
  if (times.length && end > times[times.length - 1]) times.push(end)
  const idx = pts.map(() => 0)
  const cur: (number | null)[] = pts.map(() => null)
  const flag: number[] = pts.map(() => 0)
  return times.map((t) => {
    const row: Row = { t }
    pts.forEach((p, i) => {
      while (idx[i] < p.length && p[idx[i]][0] <= t) {
        flag[i] = p[idx[i]][2]
        cur[i] = p[idx[i]++][1]
      }
      const last = list[i].tag.last_ts ? new Date(list[i].tag.last_ts!).getTime() : Infinity
      row[list[i].tag.code] = t <= last ? cur[i] : null
      row[`q:${list[i].tag.code}`] = t <= last ? flag[i] : 0
    })
    return row
  })
}

// Text shown under a value in the hover box when the reading is not good.
// Bit 1 = outside the expected range, bit 128 = corrected by a user.
function warning(tag: TagRow | undefined, v: number, q: number) {
  const outside = tag?.kind === 'instant' && ((tag.range_max !== null && v > tag.range_max) || (tag.range_min !== null && v < tag.range_min))
  if (q & 1 || outside) return { text: 'Bad value: outside expected range', color: '#dc2626' }
  if (q & 128) return { text: 'Corrected value', color: '#b45309' }
  return null
}

const tick = (hours: number) => (ms: number) =>
  new Date(ms).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    ...(hours <= 24 ? { hour: '2-digit', minute: '2-digit' } : { day: '2-digit', month: 'short' }),
  })

// The chosen period is remembered for this browser tab, so a refresh keeps it.
const SAVE_KEY = 'wg.trendPeriod'
type Saved = { preset?: number; custom?: boolean; from?: string; to?: string; range?: DateRange; today?: boolean; step?: 'raw' | 'hourly' | 'daily'; dataEnd?: string }
function readSaved(): Saved {
  try { return JSON.parse(sessionStorage.getItem(SAVE_KEY) ?? '{}') ?? {} } catch { return {} }
}

export function MultiTrend({ deviceCode, tags, selected, onRemove, height = 340 }: {
  deviceCode: string
  tags: TagRow[]
  selected: string[]
  onRemove?: (code: string) => void
  height?: number
}) {
  const [saved] = useState(readSaved)
  const [preset, setPreset] = useState(saved.preset ?? 24)
  const [custom, setCustom] = useState(saved.custom ?? false)
  const [from, setFrom] = useState(saved.from ?? '')
  const [to, setTo] = useState(saved.to ?? '')
  const [step, setStep] = useState(saved.step ?? 'raw')
  const [range, setRange] = useState<DateRange | undefined>(saved.range)
  // Inputs are read as IST, whatever the computer's time zone is.
  const picked = from && to && to > from ? { start: `${from}:00+05:30`, end: `${to}:00+05:30` } : undefined
  const hours = range ? (Date.parse(range.end) - Date.parse(range.start)) / 3600000 : preset
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const key = `${deviceCode}|${selected.join(',')}|${hours}|${range?.start}|${range?.end}|${step}`
  const res = useLoad(() => Promise.all(selected.map((c) => api.series(deviceCode, c, hours, range, step))), key, 60_000)
  // Unchanged readings keep the same array, so the one-minute update does not reset the zoom.
  const signature = JSON.stringify(res.data ?? [])
  const list = useMemo(() => res.data ?? [], [signature])
  // "Today" is the day of the newest data (export data can be older than the calendar date).
  const [dataEnd, setDataEnd] = useState<string | undefined>(saved.dataEnd)
  const [today, setToday] = useState(saved.today ?? false)
  useEffect(() => {
    if (!range && !res.loading && res.data?.[0]) setDataEnd(res.data[0].end)
  }, [res.data, res.loading, range])
  useEffect(() => {
    try { sessionStorage.setItem(SAVE_KEY, JSON.stringify({ preset, custom, from, to, range, today, step, dataEnd })) } catch { /* storage blocked: nothing is remembered */ }
  }, [preset, custom, from, to, range, today, step, dataEnd])
  const showToday = () => {
    if (!dataEnd) return
    const day = new Date(dataEnd).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
    setRange({ start: `${day}T00:00:00+05:30`, end: dataEnd })
    setToday(true)
    setCustom(false)
  }
  const data = useMemo(() => merge(list), [list])
  // Why the chart is empty: wrong times, no connection, or simply no readings.
  const badRange = custom && from !== '' && to !== '' && to <= from
  const noServer = /failed to fetch|networkerror|^5\d\d/i.test(res.error ?? '')
  const hasValues = data.some((r) => list.some((s) => r[s.tag.code] != null))

  const units = [...new Set(list.map((s) => s.tag.unit ?? ''))]
  const axisOf = (unit: string | null) => (units.indexOf(unit ?? '') === 0 ? 'left' : 'right')
  const colorOf = (code: string) => SERIES_COLORS[selected.indexOf(code) % SERIES_COLORS.length]
  const byCode = new Map(tags.map((t) => [t.code, t]))

  const stats = list.map((s) => {
    const vs = data.map((r) => r[s.tag.code]).filter((v): v is number => v !== null && v !== undefined)
    if (!vs.length) return { s, n: 0 }
    return { s, n: vs.length, min: Math.min(...vs), max: Math.max(...vs), avg: vs.reduce((a, b) => a + b, 0) / vs.length, last: vs[vs.length - 1] }
  })

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {selected.map((c) => {
            const t = byCode.get(c)
            const off = hidden.has(c)
            return (
              <span key={c} className={`group inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium transition ${off ? 'border-slate-200 text-slate-400' : 'border-slate-200 bg-white text-slate-700 shadow-sm'}`}>
                <button type="button" title={off ? 'Show' : 'Hide'} onClick={() => setHidden((h) => { const n = new Set(h); if (n.has(c)) n.delete(c); else n.add(c); return n })}
                  className="inline-flex items-center gap-2">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: off ? '#cbd5e1' : colorOf(c) }} />
                  {t?.name ?? c}{t?.unit ? <span className="text-slate-400">({t.unit})</span> : null}
                </button>
                {onRemove && selected.length > 1 && (
                  <button type="button" title="Remove" onClick={() => onRemove(c)} className="text-slate-300 hover:text-red-500"><X size={13} /></button>
                )}
              </span>
            )
          })}
        </div>
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5">
          {(['hourly', 'daily'] as const).map((m) => (
            <button key={m} type="button" onClick={() => setStep((s) => (s === m ? 'raw' : m))} title={m === 'hourly' ? 'One value per hour' : 'One value per day'}
              className={`mr-2 rounded-md border border-slate-300 px-2.5 py-1 text-xs font-semibold capitalize transition ${step === m ? 'bg-navy text-white' : 'text-slate-500 hover:text-ink'}`}>
              {m}
            </button>
          ))}
          <button type="button" onClick={showToday}
            className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${today ? 'bg-water-400 text-navy shadow-sm' : 'text-slate-500 hover:text-ink'}`}>
            Today
          </button>
          {RANGES.map((r) => (
            <button key={r.label} type="button" onClick={() => { setPreset(r.hours); setRange(undefined); setCustom(false); setToday(false) }}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${!custom && !today && preset === r.hours ? 'bg-water-400 text-navy shadow-sm' : 'text-slate-500 hover:text-ink'}`}>
              {r.label}
            </button>
          ))}
          <button type="button" onClick={() => { setCustom(true); setToday(false) }}
            className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${custom ? 'bg-water-400 text-navy shadow-sm' : 'text-slate-500 hover:text-ink'}`}>
            Custom
          </button>
        </div>
      </div>

      {custom && (
        <div className="mb-3 flex flex-wrap items-center justify-end gap-3 text-xs text-slate-600">
          <label className="flex items-center gap-1.5">From
            <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} className="rounded-md border border-slate-200 px-2 py-1" />
          </label>
          <label className="flex items-center gap-1.5">To
            <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} className="rounded-md border border-slate-200 px-2 py-1" />
          </label>
          <button type="button" disabled={!picked} onClick={() => setRange(picked)}
            className="rounded-md bg-water-400 px-3 py-1 font-semibold text-navy disabled:opacity-40">
            Show
          </button>
          {badRange && <span className="w-full text-right font-semibold text-red-600">"To" time must be after "From" time.</span>}
        </div>
      )}

      {res.loading && !res.data ? (
        <div style={{ height }}><Loading /></div>
      ) : res.error ? (
        <Notice kind="error">
          {noServer ? 'Connection error: the server is not responding. Check that the backend is running.' : `Could not load the chart: ${res.error}`}
        </Notice>
      ) : !hasValues ? (
        <div style={{ height }} className="flex flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-slate-200 text-sm text-slate-500">
          <div className="font-semibold">No readings in this period.</div>
          {list.map((s) => (
            <div key={s.tag.code} className="text-xs">
              {s.tag.name}: {s.tag.last_ts ? `last reading ${formatIST(s.tag.last_ts)}` : 'no readings received yet'}
            </div>
          ))}
        </div>
      ) : (
        <div className="animate-fade-up">
          <ResponsiveContainer width="100%" height={height}>
            <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="#eef2f6" vertical={false} />
              <XAxis dataKey="t" type="number" scale="time" domain={['dataMin', 'dataMax']} tickFormatter={tick(hours)} tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} minTickGap={40} />
              <YAxis yAxisId="left" tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={false} width={56} tickFormatter={(v) => fmtNum(v)}
                label={units[0] ? { value: units[0], angle: -90, position: 'insideLeft', fill: '#94a3b8', fontSize: 11 } : undefined} />
              {units.length > 1 && (
                <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={false} width={56} tickFormatter={(v) => fmtNum(v)}
                  label={{ value: units.slice(1).join(' / '), angle: 90, position: 'insideRight', fill: '#94a3b8', fontSize: 11 }} />
              )}
              {list.length === 1 && list[0].tag.range_max !== null && (
                <ReferenceLine yAxisId="left" y={list[0].tag.range_max!} stroke="#ef4444" strokeDasharray="4 4" label={{ value: 'expected max', fill: '#ef4444', fontSize: 10, position: 'insideTopRight' }} />
              )}
              <Tooltip
                cursor={{ stroke: '#60C1E5', strokeWidth: 1.5 }}
                content={({ active, payload, label }) =>
                  active && payload?.length ? (
                    <div className="rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-xs shadow-lg backdrop-blur">
                      <div className="mb-1 font-semibold text-slate-600">{formatIST(new Date(label as number).toISOString())}</div>
                      {payload.map((p) => {
                        const t = byCode.get(String(p.dataKey))
                        const note = warning(t, p.value as number, Number(p.payload?.[`q:${String(p.dataKey)}`] ?? 0))
                        return (
                          <div key={String(p.dataKey)}>
                          <div className="flex items-center justify-between gap-4">
                            <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: p.color }} />{t?.name ?? String(p.dataKey)}</span>
                            <b className="tabular-nums">{fmtNum(p.value as number, t?.unit)}</b>
                          </div>
                          {note && <div className="font-semibold" style={{ color: note.color }}>{note.text}</div>}
                          </div>
                        )
                      })}
                    </div>
                  ) : null
                }
              />
              {list.map((s) => (
                <Line key={s.tag.code} yAxisId={axisOf(s.tag.unit)} dataKey={s.tag.code} hide={hidden.has(s.tag.code)}
                  type="stepAfter" stroke={colorOf(s.tag.code)} strokeWidth={2} dot={false} connectNulls={false}
                  activeDot={{ r: 4, strokeWidth: 2, stroke: '#fff' }} isAnimationActive animationDuration={700} />
              ))}
              <Brush dataKey="t" height={26} stroke="#60C1E5" fill="#f1fafd" travellerWidth={8} tickFormatter={tick(hours)} />
            </LineChart>
          </ResponsiveContainer>
          <p className="mt-1 text-[11px] text-slate-400">Drag the handles under the chart to zoom. Click a name above to hide or show it. Times in IST.</p>
        </div>
      )}

      {stats.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-[11px] uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-3 py-2 text-left">Tag</th>
                <th className="px-3 py-2 text-right">Min</th>
                <th className="px-3 py-2 text-right">Avg</th>
                <th className="px-3 py-2 text-right">Max</th>
                <th className="px-3 py-2 text-right">Last</th>
                <th className="px-3 py-2 text-right">Export</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {stats.map((x) => (
                <tr key={x.s.tag.code}>
                  <td className="px-3 py-2"><span className="mr-2 inline-block h-2 w-2 rounded-full" style={{ background: colorOf(x.s.tag.code) }} />{x.s.tag.name}</td>
                  {x.n ? (
                    <>
                      <td className="px-3 py-2 text-right tabular-nums">{fmtNum(x.min, x.s.tag.unit)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{fmtNum(x.avg, x.s.tag.unit)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{fmtNum(x.max, x.s.tag.unit)}</td>
                      <td className="px-3 py-2 text-right font-semibold tabular-nums">{fmtNum(x.last, x.s.tag.unit)}</td>
                    </>
                  ) : <td colSpan={4} className="px-3 py-2 text-right text-slate-400">no readings in range</td>}
                  <td className="px-3 py-2 text-right">
                    <button type="button" onClick={() => download(qa.exportUrl(deviceCode, x.s.tag.code, hours, range), `${x.s.tag.code}.csv`).catch(() => {})} className="inline-flex items-center gap-1 text-water-600 hover:underline"><Download size={12} />CSV</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
