/** Charts of verified pre/post-monsoon water levels and availability, below the Seasonal comparison table. */
import { Bar, BarChart, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { SeasonalOverview } from '../seasonalApi'

type Row = SeasonalOverview['comparisons'][number]
type Point = { year: number; Pre: number; Post: number }

const signed = (n: number) => `${n > 0 ? '+' : ''}${n}`

function Chart({ title, unit, points }: { title: string; unit: string; points: Point[] }) {
  const data = [...points].sort((a, b) => a.year - b.year)
  return (
    <figure className="min-w-0">
      <figcaption className="text-sm font-medium text-ink">{title} ({unit})</figcaption>
      <div aria-hidden>
        <ResponsiveContainer width="100%" height={170}>
          <BarChart data={data}>
            <XAxis dataKey="year" tickLine={false} /><YAxis width={40} tickLine={false} /><Tooltip /><Legend />
            <Bar dataKey="Pre" name="Pre-monsoon" fill="#94A3B8" maxBarSize={32} radius={[4, 4, 0, 0]} />
            <Bar dataKey="Post" name="Post-monsoon" fill="#2563EB" maxBarSize={32} radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      {data.map((p) => (
        <p key={p.year} className="text-xs text-slate-600">
          {p.year}: pre {p.Pre} {unit} · post {p.Post} {unit} · difference {signed(Number((p.Post - p.Pre).toFixed(3)))} {unit}
        </p>
      ))}
    </figure>
  )
}

export function SeasonalCharts({ rows }: { rows: Row[] }) {
  // one chart per unit and type of level, so metres and feet (or height and depth) never share an axis
  const levels = new Map<string, { title: string; unit: string; points: Point[] }>()
  for (const r of rows) {
    if (r.level_change === null || r.pre_level === null || r.post_level === null || !r.post_unit) continue
    const key = `${r.level_basis}-${r.post_unit}`
    const group = levels.get(key) ?? { title: r.level_basis === 'depth' ? 'Depth to water' : 'Water level', unit: r.post_unit, points: [] }
    group.points.push({ year: r.year, Pre: r.pre_level, Post: r.post_level })
    levels.set(key, group)
  }
  const availability = rows.filter((r) => r.pre_mld !== null && r.post_mld !== null)
    .map((r) => ({ year: r.year, Pre: r.pre_mld!, Post: r.post_mld! }))
  const skipped = rows.filter((r) => r.level_change === null)
  if (!rows.length) return null

  return (
    <div className="mt-3 space-y-2">
      <div className="grid gap-4 md:grid-cols-2">
        {[...levels].map(([key, g]) => <Chart key={key} {...g} />)}
        {availability.length > 0 && <Chart title="Water availability" unit="MLD" points={availability} />}
      </div>
      {[...levels.values()].some((g) => g.title === 'Depth to water') && <p className="text-xs text-slate-500">For depth to water, a smaller number means more water.</p>}
      {skipped.map((r) => (
        <p key={r.year} className="text-xs text-slate-500">
          {r.year} water level not charted. {r.level_note}. Pre: {r.pre_level ?? 'not recorded'} {r.pre_level !== null && r.pre_unit} · post: {r.post_level ?? 'not recorded'} {r.post_level !== null && r.post_unit}
        </p>
      ))}
    </div>
  )
}
