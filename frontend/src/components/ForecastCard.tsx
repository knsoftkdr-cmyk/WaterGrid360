import { TrendingUp } from 'lucide-react'
import { useState } from 'react'
import { CartesianGrid, ComposedChart, ErrorBar, Legend, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from 'recharts'
import { agents, type Forecast } from '../api'
import { useLoad } from '../hooks'
import { tr } from '../i18n'
import { Card, Notice } from './ui'

type Row = Forecast['rows'][number]

/** Next-day forecast of energy and water, with its tested accuracy, likely range and the gaps in the data. */
export function ForecastCard() {
  const { data, error } = useLoad(agents.forecast)
  const [picked, setPicked] = useState('')
  const key = (r: Row) => `${r.site}|${r.measure}`
  const row = data?.rows.find((r) => key(r) === picked) ?? data?.rows.find((r) => r.forecast) ?? data?.rows[0]
  const f = row?.forecast

  return (
    <Card className="mt-6" title={<><TrendingUp size={14} /> {tr('Next-day forecast')}</>}>
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <p className="text-[12.5px] text-slate-500">Loading…</p>}
      {data && !row && <p className="text-[12.5px] text-slate-500">Insufficient data for reliable prediction.</p>}
      {data && row && (
        <div className="space-y-2 text-[12.5px]">
          <p className="text-[13px] text-ink">Forecast for {data.for_day}, from data {data.first_day} to {data.last_day}</p>
          <select aria-label="Site and measure" value={key(row)} onChange={(e) => setPicked(e.target.value)} className="w-full rounded-md border border-slate-200 px-2 py-1.5">
            {data.rows.map((r) => <option key={key(r)} value={key(r)}>{r.site} · {r.measure}{r.forecast ? '' : ' (insufficient data)'}</option>)}
          </select>
          {f ? (
            <p className="text-ink">
              <b className="text-xl">{f.value} {row.unit}</b>{' '}
              <span className="text-slate-600">{f.low === null ? 'Too few tests for a range.' : `likely range ${f.low} to ${f.high} ${row.unit}`}</span>
            </p>
          ) : <p className="font-semibold text-amber-700">Insufficient data for reliable prediction. <span className="font-normal">{row.reason}</span></p>}
          <p className="text-slate-600">
            Data coverage {row.coverage}% ({row.known} of {row.days} days)
            {f && ` · typical error ${f.error_pct === null ? 'unknown' : `${f.error_pct}%`} over ${f.tested} tested days`}
          </p>
          <Chart row={row} forDay={data.for_day} />
          <p className="text-[11px] text-slate-400">Breaks in the line are days without good data. The estimate does not know about breakdowns, holidays or power cuts.</p>
          {f && (
            <details className="text-[11.5px] text-slate-600">
              <summary className="cursor-pointer font-semibold text-slate-500">Validation details</summary>
              <p>Method: {f.method}. Each tested day was predicted, and its method chosen, from earlier days only.</p>
              <p>Mean absolute error {f.mae} {row.unit} · root mean square error {f.rmse} {row.unit} · bias {f.bias > 0 ? '+' : ''}{f.bias} {row.unit} (positive means predicted too high).</p>
              <p>The range is where 80% of past errors fell. It is a guide, not a guarantee.</p>
            </details>
          )}
        </div>
      )}
    </Card>
  )
}

function Chart({ row, forDay }: { row: Row; forDay: string }) {
  const f = row.forecast
  const data = [
    ...row.series.map((p) => ({ ...p, next: null as number | null, spread: undefined as number[] | undefined })),
    { day: forDay, actual: null, predicted: null, next: f?.value ?? null, spread: f && f.low !== null ? [f.value - f.low, f.high! - f.value] : undefined },
  ]
  return (
    <div role="img" aria-label={`Actual and predicted ${row.measure} in ${row.unit}`}>
      <ResponsiveContainer width="100%" height={230}>
        <ComposedChart data={data}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="day" tickFormatter={(d: string) => d.slice(5)} minTickGap={24} />
          <YAxis width={48} label={{ value: row.unit, angle: -90, position: 'insideLeft' }} />
          <Tooltip formatter={(v) => (Array.isArray(v) ? v.join(' / ') : `${v} ${row.unit}`)} />
          <Legend />
          <Line name="Actual" dataKey="actual" stroke="#0F172A" strokeWidth={2} dot={{ r: 2 }} connectNulls={false} />
          <Line name="Predicted (past tests)" dataKey="predicted" stroke="#2563EB" strokeDasharray="4 3" dot={false} connectNulls={false} />
          <Scatter name="Forecast and range" dataKey="next" fill="#D97706">
            <ErrorBar dataKey="spread" stroke="#D97706" strokeWidth={2} width={6} />
          </Scatter>
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}
