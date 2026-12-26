import { ArrowDown, ArrowUp } from 'lucide-react'
import { analytics, type AnomalyItem } from '../api'
import { useLoad } from '../hooks'
import { Card, Notice } from './ui'

const num = (v: number | null) => (v === null ? '—' : v.toLocaleString('en-IN', { maximumFractionDigits: 2 }))
const unit = (u: string | null) => (u ?? '').replace('m3', 'm³')

function Row({ i }: { i: AnomalyItem }) {
  const up = i.state === 'high'
  return (
    <tr className="border-t border-slate-100">
      <td className="py-1.5 pr-3 font-medium text-ink">{i.site_name}</td>
      <td className="pr-3 text-slate-600" title={`${i.device} · ${i.tag}`}>{i.name} <span className="text-slate-400">({i.measure})</span></td>
      <td className="px-2 text-right tabular-nums">{num(i.value)} {unit(i.unit)}</td>
      <td className="px-2 text-right tabular-nums text-slate-500" title={`Middle value of ${i.days_used} earlier days; up to ${num(i.limit)} either side is normal`}>{num(i.usual)} {unit(i.unit)}</td>
      <td className="pl-3">
        <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-medium ${up ? 'bg-amber-50 text-amber-700' : 'bg-sky-50 text-sky-700'}`}>
          {up ? <ArrowUp size={11} /> : <ArrowDown size={11} />}<span>{up ? 'Higher than usual' : 'Lower than usual'}</span>
        </span>
      </td>
    </tr>
  )
}

/** Each sensor's last complete day against its own earlier days. Fixed rules, no AI. */
export function AnomalyCard() {
  const r = useLoad(analytics.anomalies, null)
  const d = r.data
  return (
    <Card title="Unusual readings">
      {r.error && <Notice kind="error">{r.error}</Notice>}
      {!d && !r.error && <p className="text-[12.5px] text-slate-500">Comparing each sensor with its earlier days…</p>}
      {d && (
        <>
          <p className="mb-2 text-[12.5px] text-slate-500">
            {new Date(`${d.day}T00:00:00+05:30`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' })}: {d.unusual.length} of {d.unusual.length + d.counts.usual} sensors were unusual.
            {d.not_judged.length > 0 && ` ${d.not_judged.length} could not be judged (no readings that day, or fewer than ${d.min_days} earlier days).`}
          </p>
          {d.unusual.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-[12.5px]">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-1.5">Site</th><th>Reading</th><th className="px-2 text-right">That day</th><th className="px-2 text-right">Usual</th><th className="pl-3">Result</th></tr>
                </thead>
                <tbody>{d.unusual.map((i) => <Row key={`${i.device}-${i.tag}`} i={i} />)}</tbody>
              </table>
            </div>
          )}
          <p className="mt-2 text-[11px] text-slate-400">Each sensor is compared only with its own last {d.base_days} days. Unusual is a reason to look, not a confirmed fault: a pump that is run rarely also shows here.</p>
        </>
      )}
    </Card>
  )
}
