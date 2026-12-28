import { pumpEstimate } from '../api'
import { useLoad } from '../hooks'

const two = (v: number | null) => (v === null ? '-' : Number(v.toFixed(2)))

export function PumpEstimate() {
  const { data, error } = useLoad(() => pumpEstimate())
  if (error) return <p className="text-xs text-red-700">{String(error)}</p>
  if (!data) return null
  const draft = data.rows.some((r) => r.norm && !r.norm.approved)
  const missing = data.rows.some((r) => !r.norm)
  const total = data.rows.reduce((sum, r) => sum + (r.fte ?? 0), 0)
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      <h3 className="font-semibold text-navy">Pump station staff {draft ? '(draft estimate)' : 'estimate'}</h3>
      {data.rows.map((r) => (
        <p key={r.category}>
          {r.category === 'jjm' ? 'JJM' : 'Legacy'}: {r.count} station(s)
          {r.norm ? ` x ${r.norm.staff} per ${r.norm.per_qty} = ${two(r.raw)} FTE, after rounding ${two(r.fte)} (${r.norm.jurisdiction}, ${r.norm.approved ? 'approved' : 'not approved'}), benchmark ${two(r.benchmark)}` : ', no norm saved'}
        </p>
      ))}
      <p className="font-semibold">{missing ? 'Total not available: a norm is missing' : `Total: ${two(total)} FTE`}</p>
      {data.unknown > 0 && <p className="text-amber-700">{data.unknown} pump station(s) not counted: JJM or legacy not known</p>}
    </div>
  )
}
