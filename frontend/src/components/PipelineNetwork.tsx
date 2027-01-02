/** Pipeline Network layer of the Map page: show verified records, import a survey, draw a missing pipeline, review. */
import L from 'leaflet'
import { useEffect, useState, type FormEvent, type RefObject } from 'react'
import type { MapSite } from '../api'
import { useAuth, useMe } from '../auth'
import { useLoad } from '../hooks'
import { pipelineApi, type Feature } from '../pipelineApi'
import { Notice } from './ui'

const input = 'mt-0.5 block w-full rounded-md border border-slate-200 px-2 py-1 text-[13px]'
const button = 'rounded-md border border-slate-200 px-2 py-1 text-[12px] text-slate-700 hover:bg-slate-50 disabled:opacity-50'
const KIND = { pipeline: 'Pipeline', valve: 'Valve', service_area: 'Service area' }
const exact = (s?: MapSite) => (s && s.lat != null && s.lon != null && s.location_source !== 'approximate' ? L.latLng(s.lat, s.lon) : null)

export function PipelineNetwork({ map, sites }: { map: RefObject<L.Map | null>; sites: MapSite[] }) {
  const { can } = useAuth()
  const me = useMe()
  const [on, setOn] = useState(false)
  const [version, setVersion] = useState(0)
  const data = useLoad(pipelineApi.list, version)
  const [picked, setPicked] = useState<string | null>(null)
  const [mode, setMode] = useState<'' | 'draw' | 'import'>('')
  const [points, setPoints] = useState<L.LatLng[]>([])
  const [ends, setEnds] = useState({ from: '', to: '' })
  const [msg, setMsg] = useState<{ kind: 'error' | 'warn'; text: string } | null>(null)
  const rows = data.data ?? []
  const current = rows.find((r) => r.id === picked)
  const pending = rows.filter((r) => r.status === 'pending')
  const areas = rows.filter((r) => r.kind === 'service_area')

  useEffect(() => {
    const m = map.current
    if (!m || !on) return
    const group = L.layerGroup().addTo(m)
    for (const f of data.data ?? []) {
      const color = f.status === 'pending' ? '#d97706' : f.kind === 'service_area' ? '#7c3aed' : '#005A9C'
      L.geoJSON(f.geometry, {
        style: { color, weight: f.kind === 'pipeline' ? 5 : 2, dashArray: f.status === 'pending' ? '6 6' : undefined, fillOpacity: 0.08 },
        pointToLayer: (_, p) => L.circleMarker(p, { radius: 6, color, fillOpacity: 0.9 }),
      }).on('click', () => setPicked(f.id)).bindTooltip(document.createTextNode(`${KIND[f.kind]} ${f.code}`) as unknown as HTMLElement, { sticky: true }).addTo(group)
    }
    return () => { group.remove() }
  }, [map, on, data.data])

  // While drawing, each map click adds a point. A chosen asset with an exact position starts or ends the line.
  const start = exact(sites.find((s) => s.code === ends.from)), finish = exact(sites.find((s) => s.code === ends.to))
  const route = [...(start ? [start] : []), ...points, ...(finish ? [finish] : [])]
  useEffect(() => {
    const m = map.current
    if (!m || mode !== 'draw') return
    const add = (e: L.LeafletMouseEvent) => setPoints((p) => [...p, e.latlng])
    m.on('click', add)
    return () => { m.off('click', add) }
  }, [map, mode])
  useEffect(() => {
    const m = map.current
    if (!m || mode !== 'draw') return
    const line = L.polyline(route, { color: '#d97706', weight: 3 }).addTo(m)
    const dots = points.map((p) => L.circleMarker(p, { radius: 3, color: '#d97706' }).addTo(m))
    return () => { line.remove(); dots.forEach((d) => d.remove()) }
  })

  const close = () => { setMode(''); setPoints([]); setEnds({ from: '', to: '' }) }
  const run = async (fn: () => Promise<string | void>) => {
    setMsg(null)
    try {
      const text = await fn()
      if (text) setMsg({ kind: 'warn', text })
      setVersion((v) => v + 1)
    } catch (e) {
      setMsg({ kind: 'error', text: (e as Error).message })
    }
  }
  const save = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const v = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
    void run(async () => {
      await pipelineApi.draw({
        source_ref: v.source_ref, reason: v.reason,
        geometry: { type: 'LineString', coordinates: route.map((p) => [p.lng, p.lat]) },
        properties: { code: v.code, from_code: ends.from, to_code: ends.to, villages: v.villages, service_area: v.service_area, diameter_mm: v.diameter_mm, material: v.material },
      })
      close()
      return 'Saved. It needs verification by another officer.'
    })
  }
  const upload = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    void run(async () => {
      const file = (form.elements.namedItem('file') as HTMLInputElement).files![0]
      let collection: unknown
      try { collection = JSON.parse(await file.text()) } catch { throw new Error('This is not a GeoJSON file') }
      const r = await pipelineApi.import({ source_ref: (form.elements.namedItem('source_ref') as HTMLInputElement).value, collection })
      close()
      return `Imported ${r.added}, awaiting verification.${r.skipped_existing.length ? ` Already on record, skipped: ${r.skipped_existing.join(', ')}` : ''}`
    })
  }
  const review = (ids: string[], action: 'verify' | 'reject' | 'retire') => {
    const note = action === 'verify' ? undefined : window.prompt('Reason')
    if (note !== null) void run(async () => { await pipelineApi.review(ids, action, note) })
  }

  return (
    <div className="rounded-xl bg-white p-4 text-[12.5px] text-slate-700 shadow-sm ring-1 ring-slate-200">
      <label className="flex cursor-pointer items-center gap-2 text-[13px] font-semibold">
        <input type="checkbox" className="h-3.5 w-3.5 accent-navy" checked={on} onChange={() => { setOn(!on); close(); setPicked(null) }} />
        Pipeline Network
      </label>
      {on && (
        <div className="mt-2 space-y-2">
          {data.error && <Notice kind="error">{data.error}</Notice>}
          {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
          {data.data && !rows.length && <p className="text-slate-500">No pipeline records yet. Import a verified survey.</p>}
          {rows.length > 0 && <p className="text-slate-500">Blue: verified pipeline or valve · purple: service area · orange dashed: awaiting verification. Click one for details.</p>}

          {current && <Details f={current} />}
          {current && can('location.verify') && (
            <div className="flex gap-2">
              {current.status === 'pending' ? <>
                <button type="button" className={button} onClick={() => review([current.id], 'verify')}>Verify</button>
                <button type="button" className={button} onClick={() => review([current.id], 'reject')}>Reject</button>
              </> : <button type="button" className={button} onClick={() => review([current.id], 'retire')}>Retire</button>}
            </div>
          )}
          {current?.status === 'pending' && current.created_by.toLowerCase() === me.username.toLowerCase() && can('assets.manage') && (
            <button type="button" className={`${button} text-red-700`} onClick={() => {
              if (window.confirm(`Delete ${current.code}? This cannot be undone.`)) void run(async () => { await pipelineApi.remove(current.id); setPicked(null); return 'Deleted.' })
            }}>Delete</button>
          )}
          {can('location.verify') && pending.length > 0 && (
            <details>
              <summary className="cursor-pointer text-amber-600">{pending.length} awaiting verification</summary>
              <ul>{pending.map((f) => <li key={f.id}><button type="button" className="underline" onClick={() => setPicked(f.id)}>{KIND[f.kind]} {f.code}</button> · {f.source_ref}</li>)}</ul>
            </details>
          )}

          {can('assets.manage') && !mode && (
            <div className="flex gap-2">
              <button type="button" className={button} onClick={() => setMode('import')}>Import survey</button>
              <button type="button" className={button} onClick={() => setMode('draw')}>Draw missing pipeline</button>
            </div>
          )}
          {mode === 'import' && (
            <form onSubmit={upload} className="space-y-2 border-t border-slate-100 pt-2">
              <p className="text-slate-500">GeoJSON in WGS84. Properties: code (required), from_code, to_code, site_code (site codes), villages, diameter_mm, material, service_area, on_pipe.</p>
              <label className="block">Survey reference<input name="source_ref" required minLength={3} className={input} /></label>
              <input type="file" name="file" required accept=".geojson,.json" />
              <div className="flex gap-2"><button className={button}>Import</button><button type="button" className={button} onClick={close}>Cancel</button></div>
            </form>
          )}
          {mode === 'draw' && (
            <form onSubmit={save} className="space-y-2 border-t border-slate-100 pt-2">
              <p className="text-slate-500">Click the map along the real route, from source to destination. Leave an end as “Not an asset” if it is a junction.</p>
              {(['from', 'to'] as const).map((k) => (
                <label key={k} className="block">{k === 'from' ? 'From (water comes from)' : 'To'}
                  <select className={input} value={ends[k]} onChange={(e) => setEnds({ ...ends, [k]: e.target.value })}>
                    <option value="">Not an asset</option>
                    {sites.map((s) => <option key={s.code} value={s.code}>{s.name}{exact(s) ? '' : ' (no exact position)'}</option>)}
                  </select>
                </label>
              ))}
              <p>{route.length} point(s) <button type="button" className="underline" disabled={!points.length} onClick={() => setPoints(points.slice(0, -1))}>Undo last</button></p>
              <label className="block">Pipeline code<input name="code" placeholder="e.g. PL-001" required maxLength={60} className={input} /></label>
              <label className="block">Drawing or record reference<input name="source_ref" placeholder="e.g. Drawing RWS/ATP/12, sheet 3" required minLength={3} className={input} /></label>
              <label className="block">Why it is drawn by hand<input name="reason" placeholder="e.g. No GPS survey file yet" required minLength={5} className={input} /></label>
              <label className="block">Villages served (comma separated)<input name="villages" placeholder="e.g. Village A, Village B" className={input} /></label>
              <label className="block">Service area<select name="service_area" className={input}><option value="">None</option>{areas.map((a) => <option key={a.id} value={a.code}>{a.name ?? a.code}</option>)}</select></label>
              <label className="block">Diameter (mm)<input name="diameter_mm" placeholder="e.g. 300" type="number" min="1" className={input} /></label>
              <label className="block">Material<input name="material" placeholder="e.g. DI, HDPE or PVC" className={input} /></label>
              <div className="flex gap-2"><button className={button} disabled={route.length < 2}>Save</button><button type="button" className={button} onClick={close}>Cancel</button></div>
            </form>
          )}
        </div>
      )}
    </div>
  )
}

function Details({ f }: { f: Feature }) {
  const gap = (m: number | null) => (m === null ? '' : ` (line ends ${m} m from its recorded position)`)
  const lines: [string, string | null][] = [
    ['Length', f.length_m === null ? null : f.length_m >= 1000 ? `${(f.length_m / 1000).toFixed(2)} km (map geometry)` : `${f.length_m} m (map geometry)`],
    ['From', f.from_name && f.from_name + gap(f.from_gap_m)],
    ['To', f.to_name && f.to_name + gap(f.to_gap_m)],
    ['On pipeline', f.pipe_code],
    ['Valves', f.valves?.join(', ') ?? null],
    ['Served by', f.served_by],
    ['Service area', f.area_name ?? f.area_code],
    ['Villages', f.villages.join(', ') || null],
    ['Pipe', [f.diameter_mm && `${f.diameter_mm} mm`, f.material].filter(Boolean).join(' ') || null],
    ['Source', `${f.source === 'survey' ? 'Survey' : 'Drawn by hand'}: ${f.source_ref}`],
  ]
  return (
    <div className="rounded-md bg-slate-50 p-2">
      <p className="font-semibold">{KIND[f.kind]} {f.code}{f.name && ` · ${f.name}`} {f.status === 'pending' && <span className="text-amber-600">(not verified)</span>}</p>
      {lines.filter(([, v]) => v).map(([k, v]) => <p key={k}><span className="text-slate-500">{k}:</span> {v}</p>)}
      {f.kind === 'pipeline' && !f.from_name && !f.to_name && <p className="text-slate-500">No connected assets recorded.</p>}
      {f.kind === 'pipeline' && !f.area_name && !f.area_code && <p className="text-slate-500">No service area recorded.</p>}
    </div>
  )
}
