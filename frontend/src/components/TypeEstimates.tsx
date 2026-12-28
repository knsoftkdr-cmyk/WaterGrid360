import { typeEstimates } from '../api'
import { useLoad } from '../hooks'

const two = (v: number | null) => (v === null ? '-' : Number(v.toFixed(2)))
const TITLES = { rsfp: 'RSFP', ssfp: 'SSFP', oht: 'Standalone OHT', gsr: 'Standalone GSR' }
// Conflicts stated in the requirement. They need sign-off before a norm is approved.
const FLAGS = {
  rsfp: 'Sign-off needed: H7 text and the H14 header differ. Arithmetic suggests JJM 2, legacy 3.',
  ssfp: 'Sign-off needed: annex H16 uses JJM 0.66, legacy 1, which differs from summary H7.',
  oht: 'Annex example: JJM 0.5, legacy 1. Shared premises are excluded.',
  gsr: 'Sign-off needed: H24-26 use 0.5 for both, H7 text mentions legacy 1.',
}

export function TypeEstimates() {
  const { data, error } = useLoad(() => typeEstimates())
  if (error) return <p className="text-xs text-red-700">{String(error)}</p>
  if (!data) return null
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {data.map((t) => {
        const needed = t.rows.filter((r) => r.count > 0)
        const missing = needed.some((r) => !r.norm)
        const draft = t.rows.some((r) => r.norm && !r.norm.approved)
        return (
          <div key={t.type} className="space-y-1 rounded-lg border border-slate-200 p-3 text-sm">
            <h3 className="font-semibold text-navy">{TITLES[t.type]} staff {draft ? '(draft estimate)' : 'estimate'}</h3>
            {t.rows.map((r) => (
              <p key={r.category}>
                {r.category === 'jjm' ? 'JJM' : 'Legacy'}: {r.count}
                {r.norm ? ` x ${r.norm.staff} per ${r.norm.per_qty} = ${two(r.raw)} FTE, after rounding ${two(r.fte)} (${r.norm.jurisdiction}, ${r.norm.approved ? 'approved' : 'not approved'})` : ', no norm saved'}
              </p>
            ))}
            <p className="font-semibold">{missing ? 'Total not available: a norm is missing' : `Total: ${two(needed.reduce((sum, r) => sum + (r.fte ?? 0), 0))} FTE`}</p>
            {t.shared > 0 && <p className="text-slate-500">{t.shared} co-located with approved shared crew, no extra staff</p>}
            {t.unapproved > 0 && <p className="text-amber-700">{t.unapproved} co-located but sharing not approved, still counted</p>}
            {t.unknown > 0 && <p className="text-amber-700">{t.unknown} not counted: JJM or legacy not known</p>}
            <p className="text-xs text-amber-700">{FLAGS[t.type]}</p>
          </div>
        )
      })}
    </div>
  )
}
