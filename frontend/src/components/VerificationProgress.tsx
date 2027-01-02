/** Task 067: verification counters on the Map page. */
import { useState } from 'react'
import { verificationProgress, type AssetProgress } from '../api'
import { useLoad } from '../hooks'
import { Card, Notice } from './ui'

const COLOR = { Verified: '#047857', Pending: '#D97706', Rejected: '#B91C1C', Untagged: '#CBD5E1' }

function Row({ title, total, parts, percent, note }: {
  title: string; total: string; parts: [keyof typeof COLOR, number, string][]; percent: number | null; note?: string
}) {
  const sum = parts.reduce((n, p) => n + p[1], 0)
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-sm font-semibold text-ink">{title}</p>
        <p className="text-sm font-semibold tabular-nums text-ink">{percent === null ? '—' : `${percent}%`}</p>
      </div>
      <p className="text-xs text-slate-500">{total}</p>
      <div className="my-2 flex h-2 overflow-hidden rounded-full bg-slate-100" aria-hidden>
        {sum > 0 && parts.map(([k, n]) => <span key={k} style={{ width: `${(100 * n) / sum}%`, background: COLOR[k] }} />)}
      </div>
      <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600">
        {parts.map(([k, , label]) => (
          <li key={k}><span className="mr-1 inline-block h-2 w-2 rounded-full" style={{ background: COLOR[k] }} />{k} <b className="tabular-nums">{label}</b></li>
        ))}
      </ul>
      {note && <p className="mt-1 text-xs text-slate-500">{note}</p>}
    </div>
  )
}

const parts = (a: AssetProgress): [keyof typeof COLOR, number, string][] =>
  ([['Verified', a.verified], ['Pending', a.pending], ['Rejected', a.rejected], ['Untagged', a.untagged]] as const)
    .map(([k, n]) => [k, n, String(n)])

export function VerificationProgress() {
  const [cutoff, setCutoff] = useState('')
  const data = useLoad(() => verificationProgress(cutoff), `progress-${cutoff}`, 30_000)
  const d = data.data
  const p = d?.pipelines

  return (
    <div className="xl:col-span-2">
      <Card title="Verification progress" action={
        <label className="flex items-center gap-2 text-xs text-slate-500">Cutoff date
          <input type="date" value={cutoff} onChange={(e) => setCutoff(e.target.value)} className="rounded-md border border-slate-200 px-2 py-1 text-xs" />
          {cutoff && <button type="button" onClick={() => setCutoff('')} className="text-water-600 underline">Today</button>}
        </label>
      }>
        {data.error && <Notice kind="error">{data.error}</Notice>}
        {d && p && (
          <div className="grid gap-6 md:grid-cols-3">
            <Row title="Sites (location)" total={`${d.sites.total} registered · ${d.sites.new} newly tagged this month`} parts={parts(d.sites)} percent={d.sites.percent} />
            <Row title="Devices (assets)" total={`${d.devices.total} registered · ${d.devices.new} newly tagged this month`} parts={parts(d.devices)} percent={d.devices.percent} />
            <Row title="Pipelines" total={`${p.total_km} km mapped`} percent={p.percent}
              parts={[['Verified', p.verified_km, `${p.verified_km} km`], ['Pending', p.pending_km, `${p.pending_km} km`], ['Rejected', p.rejected_km, `${p.rejected_km} km`]]}
              note={!p.reliable ? 'No percentage: pipelines were retired after this date.' : p.total_km ? 'Share of mapped length only, not of unmapped pipelines.' : 'No pipelines mapped yet.'} />
          </div>
        )}
      </Card>
    </div>
  )
}
