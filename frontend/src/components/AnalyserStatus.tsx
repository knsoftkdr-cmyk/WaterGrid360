/** Task 086: reading validity, calibration and limit status of the analysers on a site or device. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { session } from '../api'
import { useAuth } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Notice } from './ui'

type Row = { num: number; tag: string; device: string; unit: string | null; value: number | null; at: string | null; water: string; validity: string; calibration: string; limit: string; to_verify: boolean; lab?: { value: number; collected_at: string; outcome: string; sample_code: string } | null }

const VALIDITY: Record<string, [string, string]> = { valid: ['Valid', 'ok'], suspect: ['Suspicious', 'due_soon'], invalid: ['Invalid', 'breached'], stale: ['Stale', 'due_soon'], no_data: ['No data', 'none'] }
const CAL: Record<string, [string, string]> = { approved: ['Calibrated', 'ok'], not_approved: ['No approved calibration', 'due_soon'], expired: ['Calibration expired', 'breached'], failed: ['Calibration failed', 'breached'] }
const LIMIT: Record<string, [string, string]> = { within: ['Within limit', 'ok'], violation: ['Limit violation', 'breached'], needs_verification: ['Outside limit: verify first', 'due_soon'], insufficient: ['Insufficient reliable data', 'none'], raw: ['Raw water: no limit', 'none'] }

async function call(path: string, body?: unknown) {
  const res = await fetch(`/api/v1/quality/analysers${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `Request failed (${res.status})`)
  return res.json()
}

export function AnalyserStatus({ site, device }: { site?: string; device?: string }) {
  const [version, setVersion] = useState(0)
  const [error, setError] = useState('')
  const query = new URLSearchParams(site ? { site } : { device: device ?? '' }).toString()
  const { data, error: failed } = useLoad<Row[]>(() => call(`?${query}`), `${query}:${version}`, 60_000)
  const { can } = useAuth()
  if (failed) return <Notice kind="error">{failed}</Notice>
  if (!data?.length) return null

  const confirm = async (r: Row) => {
    const note = window.prompt('How was this reading verified (field or laboratory test)?')
    if (!note) return
    try { await call('/confirm', { num: r.num, at: r.at, note }); setError(''); setVersion((v) => v + 1) } catch (e) { setError((e as Error).message) }
  }

  return (
    <div className="mb-5">
      <Card title="Analyser reading status" action={<Link className="text-[12px] text-water-700 hover:underline" to="/quality">Data Quality</Link>}>
        {error && <Notice kind="error">{error}</Notice>}
        <ul className="divide-y divide-slate-100 text-[13px]">
          {data.map((r) => (
            <li key={r.num} className="flex flex-wrap items-center gap-2 py-2">
              <span className="min-w-48 flex-1"><b>{r.tag}</b> <span className="text-slate-500">{r.value ?? '—'} {r.unit} · {r.at ? formatIST(r.at) : 'never'}</span>
                {r.lab && <span className="block text-[12px] text-slate-500">Lab: {r.lab.value} · {formatIST(r.lab.collected_at)} · {r.lab.sample_code}{r.lab.outcome === 'fail' && ' · Fail'}</span>}</span>
              {[VALIDITY[r.validity], CAL[r.calibration], LIMIT[r.limit]].map(([label, tone]) => <Badge key={label} status={tone} label={label} />)}
              {r.to_verify && can('quality.manage') && <button type="button" className="text-water-700 hover:underline" onClick={() => confirm(r)}>Confirm genuine</button>}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
