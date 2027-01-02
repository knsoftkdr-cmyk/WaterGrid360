/** Pre/post-monsoon water quality, inside the seasonal assessment tab of a source. */
import { useState } from 'react'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useLoad } from '../hooks'
import { seasonalApi } from '../seasonalApi'
import { Badge, Card, Notice } from './ui'

export function WaterQualityComparison({ sourceId }: { sourceId: string }) {
  const data = useLoad(() => seasonalApi.quality(sourceId), `water-quality-${sourceId}`)
  const [picked, setPicked] = useState(0)
  const d = data.data
  const y = d?.years.find((x) => x.year === picked) ?? d?.years[0]
  const value = (s: { average: number; min: number; max: number } | null) =>
    s ? <>{s.average} <span className="text-xs text-slate-500">({s.min} to {s.max})</span></> : <span className="text-slate-500">Insufficient sensor data</span>
  const signed = (n: number) => `${n > 0 ? '+' : ''}${n}`

  return (
    <Card title="Water Quality Comparison" action={d && d.years.length > 1 && (
      <select aria-label="Year" value={y?.year} onChange={(e) => setPicked(Number(e.target.value))} className="rounded-md border border-slate-200 px-2 py-1 text-xs">
        {d.years.map((x) => <option key={x.year}>{x.year}</option>)}
      </select>
    )}>
      {data.error && <Notice kind="error">{data.error}</Notice>}
      {d && !y && <p className="text-sm text-slate-500">Shown once a season is scheduled for this source.</p>}
      {d && y && (
        <div className="space-y-3 text-sm">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="text-left text-xs text-slate-500"><tr>{['Parameter', 'Pre-monsoon average', 'Post-monsoon average', 'Difference', ''].map((h) => <th key={h} className="py-1 pr-4 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">{y.sensors.map((r) => (
                <tr key={`${r.parameter}-${r.sensor}`}>
                  <td className="py-1.5 pr-4"><b>{r.parameter}</b> {r.unit}<span className="block text-xs text-slate-500">{r.sensor ?? 'No sensor at this source'}</span></td>
                  <td className="pr-4">{value(r.pre)}</td><td className="pr-4">{value(r.post)}</td>
                  <td className="pr-4">{r.change === null ? '—' : signed(r.change)}</td>
                  <td>{r.worse && <Badge status="breached" label="Deteriorated" />}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            {y.sensors.filter((r) => r.pre && r.post).map((r) => (
              <figure key={`${r.parameter}-${r.sensor}`} aria-label={`${r.parameter}: ${r.pre!.average} before, ${r.post!.average} after`}>
                <figcaption className="text-xs font-medium text-slate-600">{r.parameter}{r.unit && ` (${r.unit})`}</figcaption>
                <ResponsiveContainer width="100%" height={130}>
                  <BarChart data={[{ season: 'Pre', average: r.pre!.average }, { season: 'Post', average: r.post!.average }]}>
                    <XAxis dataKey="season" tickLine={false} /><YAxis width={32} tickLine={false} /><Tooltip />
                    <Bar dataKey="average" fill={r.worse ? '#B91C1C' : '#2563EB'} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </figure>
            ))}
          </div>
          {y.tests.length > 0 && (
            <div>
              <p className="font-medium">Approved test results (untreated water)</p>
              {y.tests.map((t) => (
                <p key={`${t.parameter}-${t.source}`} className="text-slate-600">
                  {t.parameter} · {t.source}: pre {t.pre_monsoon ? `${t.pre_monsoon.average} ${t.unit} (${t.pre_monsoon.count})` : 'none'} · post {t.post_monsoon ? `${t.post_monsoon.average} ${t.unit} (${t.post_monsoon.count})` : 'none'}
                </p>
              ))}
            </div>
          )}
          <p className="text-xs text-slate-500">Sensor trends are indicative only and are not a water quality certification. A season needs valid readings on at least {d.minimum_days} days.</p>
        </div>
      )}
    </Card>
  )
}
