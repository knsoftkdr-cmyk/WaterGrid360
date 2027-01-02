/** Expandable stored evidence under an AI recommendation. Fetched only when opened. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'

type Signal = { tag_id: string; name: string; unit: string | null; latest_at: string | null; latest: number | null; good_24h: number; bad_24h: number; low: number | null; high: number | null; average: number | null; previous: number | null }
type Record = { ref: string; title: string; confirmed_cause: string | null }
type Device = { device: string; device_name: string; site_name: string; until: string; signals: Signal[]; limitations: string[]; confirmed: Record[]; open_incidents: Record[] }
type Ask = { devices?: string[]; site?: string; incident?: string; until?: string }

const n = (v: number | null) => (v === null ? '—' : Number(v.toFixed(2)))

async function load(a: Ask): Promise<Device[]> {
  const q = new URLSearchParams()
  a.devices?.slice(0, 6).forEach((d) => q.append('device', d))
  for (const k of ['site', 'incident', 'until'] as const) if (a[k]) q.set(k, a[k]!)
  const res = await fetch(`/api/v1/ai/evidence?${q}`, { headers: { Authorization: `Bearer ${session.token()}` } })
  if (!res.ok) throw new Error(`Evidence could not be loaded (${res.status})`)
  return res.json()
}

function Body(a: Ask) {
  const data = useLoad(() => load(a), JSON.stringify(a))
  if (data.error) return <p className="text-red-700">{data.error}</p>
  if (!data.data) return <p>Loading…</p>
  if (!data.data.length) return <p>No device is linked, so there are no sensor readings to show. Verify on site before acting.</p>
  return (
    <div className="space-y-3">
      {data.data.map((d) => (
        <div key={d.device} className="space-y-1">
          <p><Link className="font-semibold text-water-700 underline" to={`/devices/${encodeURIComponent(d.device)}`}>{d.device_name}</Link> · {d.device} · {d.site_name}</p>
          <p className="text-slate-500">Last 24 hours up to {formatIST(d.until)}, compared with the 24 hours before.</p>
          {d.signals.map((s) => (
            <p key={s.tag_id} title={`Tag ID ${s.tag_id}`}>
              <b>{s.name}</b> <span className="text-slate-400">tag {s.tag_id.slice(0, 8)}</span>: {s.latest_at ? <>{n(s.latest)} {s.unit} at {formatIST(s.latest_at)}</> : 'no good reading'}
              {s.good_24h > 0 && <> · average {n(s.average)} (range {n(s.low)} to {n(s.high)}, {s.good_24h} readings); earlier average {n(s.previous)} {s.unit}</>}
            </p>
          ))}
          {d.limitations.map((l) => <p key={l} className="text-amber-700">{l}</p>)}
          {d.confirmed.map((r) => <p key={r.ref} className="text-emerald-700">Engineer-confirmed earlier fault (<Link className="underline" to={`/incidents/${r.ref}`}>{r.ref}</Link>): {r.confirmed_cause}</p>)}
          {d.open_incidents.map((r) => <p key={r.ref}>Open incident, cause not confirmed: <Link className="underline" to={`/incidents/${r.ref}`}>{r.ref}</Link> {r.title}</p>)}
        </div>
      ))}
    </div>
  )
}

export function AiEvidence(a: Ask) {
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-1 text-[11.5px] text-slate-600">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="font-semibold text-slate-500 underline">
        {open ? 'Hide readings' : 'Show supporting readings'}
      </button>
      {open && <div className="mt-1 rounded-md border border-slate-200 p-2"><Body {...a} /></div>}
    </div>
  )
}
