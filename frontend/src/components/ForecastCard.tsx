import { TrendingUp } from 'lucide-react'
import { agents } from '../api'
import { useLoad } from '../hooks'
import { tr } from '../i18n'
import { Card, Notice } from './ui'

/** Next-day forecast of energy and water, with how wrong the method was on recent days. */
export function ForecastCard() {
  const { data, error } = useLoad(agents.forecast)
  return (
    <Card className="mt-6" title={<><TrendingUp size={14} /> {tr('Next-day forecast')}</>}>
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <p className="text-[12.5px] text-slate-500">Loading…</p>}
      {data && (
        <>
          <p className="mb-2 text-[13px] text-ink">Forecast for {data.for_day}, from data up to {data.last_day}</p>
          <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto text-[12.5px]">
            {data.rows.map((r) => (
              <li key={`${r.site}-${r.measure}`} className="flex flex-wrap gap-x-3 py-1.5">
                <b className="font-semibold text-ink">{r.site}</b>
                <span className="text-slate-600">{r.measure}</span>
                <span className="ml-auto text-ink">{r.forecast ? `${r.forecast.value} ${r.unit}` : 'not enough data'}</span>
                {r.forecast && (
                  <span className="text-slate-500">{r.forecast.method} · {r.forecast.error_pct === null ? 'error unknown' : `typical error ${r.forecast.error_pct}%`}</span>
                )}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-slate-400">A simple estimate from past days. It does not know about breakdowns, holidays or power cuts.</p>
        </>
      )}
    </Card>
  )
}
