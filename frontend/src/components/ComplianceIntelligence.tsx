import { useState } from 'react'
import { Link } from 'react-router-dom'
import { agents, compliance, type ComplianceItem, type ComplianceStatus } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { field } from './incidentUi'
import { Badge, Card, Loading, Notice } from './ui'

const STATUS: Record<ComplianceStatus, [string, string]> = {
  non_compliant: ['offline', 'Non-compliant'], needs_verification: ['delayed', 'Needs verification'], compliant: ['ok', 'Compliant'],
}
const button = 'rounded-lg border px-3 py-1.5 text-[12px] font-medium disabled:opacity-50'

export function ComplianceIntelligence() {
  const { can } = useAuth()
  const [period, setPeriod] = useState<{ start?: string; end?: string }>({})
  const [only, setOnly] = useState<ComplianceStatus | null>(null)
  const [tick, setTick] = useState(0)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const res = useLoad(() => compliance.get(period.start, period.end), `${period.start}|${period.end}|${tick}`)
  const ai = useLoad(agents.status)
  const items = res.data?.items ?? []
  const start = period.start ?? res.data?.start ?? ''
  const end = period.end ?? res.data?.end ?? ''
  const violated = [...new Set(items.filter((x) => x.status === 'non_compliant').map((x) => x.site))]

  async function run() {
    setBusy(true)
    setErr(null)
    try {
      await compliance.advise(res.data?.start, res.data?.end)
      setTick((t) => t + 1)
    } catch (e) {
      setErr((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <Card title="Compliance intelligence" action={ai.data?.enabled && can('incident.assign') && items.some((x) => x.status !== 'compliant') &&
      <button type="button" disabled={busy || res.loading} onClick={run} className={`${button} border-slate-200 bg-white hover:bg-slate-50`}>
        {busy ? 'Working…' : 'Get AI risk analysis'}
      </button>}>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {(Object.keys(STATUS) as ComplianceStatus[]).map((s) => (
            <button key={s} type="button" aria-pressed={only === s} onClick={() => setOnly(only === s ? null : s)}
              className={`${button} ${only === s ? 'border-water-400 bg-water-50' : 'border-slate-200 bg-white hover:bg-slate-50'}`}>
              <span>{STATUS[s][1]}</span> <b data-notranslate>{items.filter((x) => x.status === s).length}</b>
            </button>
          ))}
        </div>
        <div className="flex gap-2 text-xs text-slate-500">
          <label>From<input type="date" value={start} max={end} onChange={(e) => e.target.value && setPeriod({ start: e.target.value, end })} className={field} /></label>
          <label>To<input type="date" value={end} min={start} onChange={(e) => e.target.value && setPeriod({ start, end: e.target.value })} className={field} /></label>
        </div>
      </div>
      {err && <div className="mb-3"><Notice kind="error">{err}</Notice></div>}
      {res.error ? <Notice kind="error">{res.error}</Notice> : !res.data ? <Loading /> : (
        <div className={res.loading ? 'loading-dim' : ''}>
          {violated.length > 0 && <p className="mb-3 text-[13px] text-slate-600">Sites with violations: <b data-notranslate>{violated.join(', ')}</b></p>}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-[13px]">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-2 pr-3">Requirement and site</th><th className="px-3">Status</th><th className="px-3">Evidence</th><th className="px-3">Risk and action</th></tr>
              </thead>
              <tbody>{items.filter((x) => !only || x.status === only).map((x) => <Row key={x.id} x={x} />)}</tbody>
            </table>
          </div>
          <p className="mt-3 text-[11px] text-slate-400">
            Sample data is excluded. Compliant means the recorded evidence is complete; it is not a laboratory or legal certification.
            {items.some((x) => x.ai) && ' AI analysis can be wrong: check before acting.'}
          </p>
        </div>
      )}
    </Card>
  )
}

function Row({ x }: { x: ComplianceItem }) {
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="py-2.5 pr-3" data-notranslate>
        <div className="font-semibold text-ink">{x.requirement}</div>
        <div className="text-[11px] text-slate-500">{x.site}</div>
        <div className="text-[11px] text-slate-500">{x.standard} · <Link className="text-water-600 hover:underline" to={`?r=${x.report}`}>{x.report}</Link></div>
      </td>
      <td className="px-3 py-2.5 whitespace-nowrap"><Badge status={STATUS[x.status][0]} label={STATUS[x.status][1]} /></td>
      <td className="max-w-xs px-3 py-2.5 text-slate-600" data-notranslate>{x.evidence}</td>
      <td className="max-w-xs px-3 py-2.5" data-notranslate>
        {x.risk && <div className={x.risk === 'high' ? 'font-semibold text-red-700' : 'font-semibold text-amber-700'}>{x.risk === 'high' ? 'High risk' : 'Medium risk'}</div>}
        {x.action && <div className="text-ink">{x.action}</div>}
        {x.ai && <div className="mt-1 text-slate-600"><b>AI:</b> {x.ai.risk} {x.ai.action}</div>}
      </td>
    </tr>
  )
}
