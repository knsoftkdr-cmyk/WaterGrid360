import { Activity } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../api'
import { fmtNum, formatIST } from '../hooks'
import { appendSamples, type NtuSample } from '../liveSamples'
import { Notice } from './ui'

const POLL_MS = 10_000
const BIS_LIMIT = 5 // drinking-water limit, as stated on the Alerts page

/** Live NTU trend. New readings are appended to the data already on screen; nothing is reloaded or reset. */
export function LiveNtuChart({ deviceCode, tagCode }: { deviceCode: string; tagCode: string }) {
  const [samples, setSamples] = useState<NtuSample[]>([])
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const cursor = useRef<string | null>(null)

  useEffect(() => {
    let alive = true
    let busy = false
    cursor.current = null
    const poll = async () => {
      if (busy || document.hidden) return
      busy = true
      try {
        const res = await api.ntuSamples(deviceCode, tagCode, cursor.current)
        if (!alive) return
        if (res.cursor) cursor.current = res.cursor
        setSamples((cur) => appendSamples(cur, res.samples))
        setError('')
        setReady(true)
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : String(e))
      } finally {
        busy = false
      }
    }
    poll()
    const timer = setInterval(poll, POLL_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [deviceCode, tagCode])

  const last = samples[samples.length - 1]
  return (
    <section className="mt-6 animate-fade-up overflow-hidden rounded-lg border border-slate-200">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-5 py-2.5">
        <span className="inline-flex items-center gap-2 text-[12px] font-semibold uppercase tracking-wider text-slate-500">
          <Activity size={14} className="text-water-600" /> Live NTU
          <span className={`h-2 w-2 rounded-full ${error ? 'bg-red-500' : 'animate-pulse bg-emerald-500'}`} />
        </span>
        <span className="text-[11px] text-slate-400">
          {last ? `Latest ${fmtNum(last.v, 'NTU')} · ${formatIST(new Date(last.t).toISOString())}` : 'Checking every 10 s'}
        </span>
      </div>
      <div className="p-5">
        {error && <Notice kind="error">{error}</Notice>}
        {ready && !samples.length ? (
          <p className="text-sm text-slate-500">No valid NTU readings yet. New readings appear here as they arrive.</p>
        ) : samples.length > 0 && (
          <div style={{ height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={samples} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="t" type="number" scale="time" domain={['dataMin', 'dataMax']} minTickGap={40} tickLine={false}
                  tick={{ fontSize: 11, fill: '#64748b' }} axisLine={{ stroke: '#e2e8f0' }}
                  tickFormatter={(ms: number) => new Date(ms).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })} />
                <YAxis width={48} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: '#64748b' }} domain={[0, (max: number) => Math.max(BIS_LIMIT, Math.ceil(max))]} />
                <Tooltip labelFormatter={(ms) => formatIST(new Date(Number(ms)).toISOString())} formatter={(v) => [fmtNum(Number(v), 'NTU'), 'Turbidity']}
                  contentStyle={{ borderRadius: 10, border: '1px solid #e2e8f0', fontSize: 12 }} />
                <ReferenceLine y={BIS_LIMIT} stroke="#dc2626" strokeDasharray="4 4" label={{ value: 'BIS limit 5 NTU', fontSize: 10, fill: '#dc2626', position: 'insideTopRight' }} />
                <Line type="monotone" dataKey="v" stroke="#1566b5" strokeWidth={1.8} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </section>
  )
}
