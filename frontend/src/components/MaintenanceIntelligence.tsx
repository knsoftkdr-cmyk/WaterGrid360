import { spareApi } from '../spareApi'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { agents, maintenance, type DeviceAssessment } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { Badge, Card, Loading, Notice } from './ui'

const PRIORITY = { high: ['offline', 'High'], medium: ['delayed', 'Medium'], low: ['ok', 'Low'] } as const

export function MaintenanceIntelligence({ refreshKey }: { refreshKey: number }) {
  const spares = useLoad(spareApi.availability, refreshKey)
  const { can } = useAuth()
  const [tick, setTick] = useState(0)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const intel = useLoad(maintenance.intelligence, `${refreshKey}|${tick}`, 60_000)
  const ai = useLoad(agents.status)
  const all = intel.data?.devices ?? []
  const rows = all.filter((d) => d.has_facts)
  const bare = all.filter((d) => !d.has_facts)

  async function run() {
    setBusy(true)
    setErr(null)
    try {
      await maintenance.advise()
      setTick((t) => t + 1)
    } catch (e) {
      setErr((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <Card title="AI maintenance intelligence" action={ai.data?.enabled && can('incident.assign') && rows.length > 0 &&
      <button type="button" disabled={busy} onClick={run}
        className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[12px] font-medium hover:bg-slate-50 disabled:opacity-50">
        {busy ? 'Working…' : 'Get AI recommendations'}
      </button>}>
      {err && <div className="mb-3"><Notice kind="error">{err}</Notice></div>}
      {intel.error ? <Notice kind="error">{intel.error}</Notice> : !intel.data ? <Loading /> : (
        <>
          {rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-[13px]">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-2 pr-3">Device</th><th className="px-3">Priority</th><th className="px-3">Why</th><th className="px-3">What to do</th></tr>
                </thead>
                <tbody>{rows.map((d) => <Row key={d.code} d={d} stock={spares.data?.[d.code]} />)}</tbody>
              </table>
            </div>
          )}
          {bare.length > 0 && (
            <details className="mt-3 text-[12px] text-slate-500">
              <summary className="cursor-pointer">Insufficient service history: <span data-notranslate>{bare.length}</span> {rows.length ? 'other devices' : 'devices'}</summary>
              <p className="mt-1" data-notranslate>{bare.map((d) => `${d.name} (${d.site_name})`).join(', ')}</p>
            </details>
          )}
          {all.length === 0 && <p className="text-sm text-slate-500">No devices are registered.</p>}
          <p className="mt-3 text-[11px] text-slate-400">
            Priority is set by fixed rules from approved service records, incidents (recurrence over {intel.data.window_days} days) and overdue schedules.
            {rows.some((d) => d.ai_action) && ' AI recommendations can be wrong: check before acting.'}
          </p>
        </>
      )}
    </Card>
  )
}

function Row({ d, stock }: { d: DeviceAssessment; stock?: { parts: number; in_stock: number } }) {
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="py-2.5 pr-3" data-notranslate>
        <Link className="font-semibold text-ink hover:underline" to={`/devices/${d.code}`}>{d.name}</Link>
        <div className="text-[11px] text-slate-500">{d.site_name}</div>
      </td>
      <td className="px-3 py-2.5">{d.priority
        ? <Badge status={PRIORITY[d.priority][0]} label={PRIORITY[d.priority][1]} />
        : <Badge status="none" label="Insufficient service history" />}</td>
      <td className="px-3 py-2.5 text-slate-600" data-notranslate>{d.reasons.map((r) => <div key={r}>{r}</div>)}{stock && <div className={stock.in_stock ? 'text-emerald-700' : 'text-red-700'}>Spares: {stock.in_stock} of {stock.parts} compatible part(s) in stock</div>}</td>
      <td className="max-w-sm px-3 py-2.5 text-ink" data-notranslate>
        {d.action}
        {d.ai_action && <div className="mt-1 text-slate-600"><span className="font-semibold">AI: </span>{d.ai_action}</div>}
      </td>
    </tr>
  )
}
