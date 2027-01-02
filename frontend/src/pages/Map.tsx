import { VerificationProgress } from '../components/VerificationProgress'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { Crosshair, MapPin, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { gis, type MapRisk, type MapSite, type RiskArea, type RiskType } from '../api'
import { useAuth } from '../auth'
import { VERIFICATION } from '../components/LocationVerification'
import { ImpactLayer } from '../components/Impact'
import { PipelineNetwork } from '../components/PipelineNetwork'
import { Loading, Notice, PageHeader } from '../components/ui'
import { RISK_COLOR, RISK_LABEL, riskAreas, riskBadges, riskHtml } from '../riskLayer'
import { formatIST, freshness, SITE_TYPE_LABEL, timeAgo, useLoad } from '../hooks'

// Status colours (fixed meaning, always paired with a text label in the legend and popup).
const STATE = {
  critical: { color: '#DC2626', label: 'Critical alert' },
  warning: { color: '#E07B39', label: 'Warning alert' },
  ok: { color: '#2BA88F', label: 'Reporting, no alert' },
  silent: { color: '#94A3B8', label: 'No recent real data' },
} as const
type State = keyof typeof STATE

const LETTER: Record<string, string> = {
  intake: 'I', wtp: 'W', pump_house: 'P', glbr: 'R', glsr: 'R', sump: 'S',
  trunk_main: 'M', branch_line: 'M', bulk_industrial: 'M', municipal_supply: 'M', housing: 'M', office: 'O',
}
const SOURCE: Record<string, string> = {
  surveyed: 'Surveyed on site',
  mirrant: 'From Mirrant device record',
  approximate: 'Approximate (village centre)',
}

function stateOf(s: MapSite): State {
  if (s.alert_level === 3) return 'critical'
  if (s.alert_level === 2) return 'warning'
  const f = freshness(s.last_data_at)
  return f === 'none' || f === 'offline' ? 'silent' : 'ok'
}

/** Sites sharing one approximate point (e.g. Tadipatri town centre) are fanned out so each can be clicked. */
function spread(sites: MapSite[]): Map<string, [number, number]> {
  const groups = new Map<string, MapSite[]>()
  for (const s of sites) {
    if (s.lat == null || s.lon == null) continue
    const k = `${s.lat.toFixed(4)},${s.lon.toFixed(4)}`
    groups.set(k, [...(groups.get(k) ?? []), s])
  }
  const out = new Map<string, [number, number]>()
  for (const g of groups.values()) {
    g.forEach((s, i) => {
      if (g.length === 1) return out.set(s.code, [s.lat!, s.lon!])
      const a = (2 * Math.PI * i) / g.length
      out.set(s.code, [s.lat! + 0.006 * Math.sin(a), s.lon! + 0.006 * Math.cos(a)])
    })
  }
  return out
}

export function MapPage() {
  const [version, setVersion] = useState(0)
  const res = useLoad(gis.sites, version, 120_000)
  const risk = useLoad(gis.risks, version, 120_000)
  return (
    <>
      <PageHeader title="Scheme map"
        subtitle="Every site of the scheme on the map, coloured by its current state. Click a site for details." />
      {res.error && <Notice kind="error">{res.error}</Notice>}
      {!res.data ? <Loading /> : <MapView sites={res.data} risks={risk.data?.risks} areas={risk.data?.areas} riskError={risk.error} onChanged={() => setVersion((v) => v + 1)} />}
    </>
  )
}

function MapView({ sites, risks, areas, riskError, onChanged }: {
  sites: MapSite[]; risks?: MapRisk[]; areas?: RiskArea[]; riskError: string | null; onChanged: () => void
}) {
  const { can } = useAuth()
  const navigate = useNavigate()
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const layer = useRef<L.LayerGroup | null>(null)
  const fitted = useRef(false)
  const [hidden, setHidden] = useState<State[]>([])
  const [picking, setPicking] = useState<MapSite | null>(null)
  const [pick, setPick] = useState<{ lat: string; lon: string }>({ lat: '', lon: '' })
  const [err, setErr] = useState<string | null>(null)
  const [riskOff, setRiskOff] = useState<RiskType[]>([])
  const pickRef = useRef<MapSite | null>(null)
  pickRef.current = picking

  const placed = useMemo(() => sites.filter((s) => s.lat != null), [sites])
  const missing = sites.filter((s) => s.lat == null)
  const pos = useMemo(() => spread(placed), [placed])
  const counts = (Object.keys(STATE) as State[]).map((k) => [k, placed.filter((s) => stateOf(s) === k).length] as const)

  const shown = (risks ?? []).filter((r) => !riskOff.includes(r.type))
  const siteCount = (t: RiskType) => new Set((risks ?? []).filter((r) => r.type === t).map((r) => r.site_code)).size
  const unplaced = missing.filter((s) => shown.some((r) => r.site_code === s.code))

  // create the map once
  useEffect(() => {
    if (!box.current || map.current) return
    const m = L.map(box.current, { zoomControl: true, attributionControl: true }).setView([14.95, 77.95], 10)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '&copy; OpenStreetMap contributors',
    }).addTo(m)
    m.on('click', (e: L.LeafletMouseEvent) => {
      if (pickRef.current) setPick({ lat: e.latlng.lat.toFixed(5), lon: e.latlng.lng.toFixed(5) })
    })
    layer.current = L.layerGroup().addTo(m)
    map.current = m
    return () => { m.remove(); map.current = null }
  }, [])

  // draw markers
  useEffect(() => {
    const m = map.current, g = layer.current
    if (!m || !g) return
    g.clearLayers()
    // Areas of sites hidden by the Site state filter stay hidden too.
    const visible = new Set(placed.filter((s) => !hidden.includes(stateOf(s))).map((s) => s.code))
    riskAreas(areas ?? [], shown.filter((r) => visible.has(r.site_code)), g)
    for (const s of placed) {
      const st = stateOf(s)
      if (hidden.includes(st)) continue
      const p = pos.get(s.code)!
      const approx = s.location_source === 'approximate'
      const icon = L.divIcon({
        className: '',
        iconSize: [26, 26],
        iconAnchor: [13, 13],
        html: `<div title="${s.name}" style="width:26px;height:26px;border-radius:50%;background:${STATE[st].color};
          border:2px ${approx ? 'dashed' : 'solid'} #fff;box-shadow:0 1px 4px rgba(0,0,0,.4);color:#fff;font:600 11px/22px system-ui;
          text-align:center">${LETTER[s.site_type] ?? '•'}</div>`,
      })
      const mine = shown.filter((r) => r.site_code === s.code)
      if (mine.length) riskBadges(p, mine).addTo(g)
      const mk = L.marker(p, { icon }).addTo(g)
      const div = document.createElement('div')
      div.style.minWidth = '220px'
      div.innerHTML = `
        <div style="font-weight:600;font-size:13px;color:#0f2a44">${s.name}</div>
        <div style="color:#64748b;font-size:11px;margin-bottom:6px">${SITE_TYPE_LABEL[s.site_type] ?? s.site_type} · ${s.device_count} device(s)</div>
        <div style="font-size:12px"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${STATE[st].color};margin-right:5px"></span>${STATE[st].label}</div>
        <div style="font-size:12px;color:#334155">Last real data: ${s.last_data_at ? `${formatIST(s.last_data_at)} (${timeAgo(s.last_data_at)})` : 'never'}</div>
        <div style="font-size:12px;color:#334155">Open alerts: <b>${s.open_alerts}</b> · Open incidents: <b>${s.open_incidents}</b></div>
        <div style="font-size:11px;color:${approx ? '#b45309' : '#64748b'};margin-top:6px">Position: ${SOURCE[s.location_source ?? ''] ?? '—'}${s.location_note ? ` — ${s.location_note}` : ''}</div>
        <div style="font-size:11px;margin-top:2px"><span style="color:#64748b">Location verification:</span> <b style="color:${VERIFICATION[s.verification]?.color}">${VERIFICATION[s.verification]?.label ?? '—'}</b></div>
        ${riskHtml(mine)}
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px">
          <button data-go style="background:#0f2a44;color:#fff;border:0;border-radius:6px;padding:4px 9px;font-size:12px;cursor:pointer">Open site</button>
          ${can('location.capture') ? '<button data-verify style="border:1px solid #cbd5e1;border-radius:6px;padding:4px 9px;font-size:12px;background:#fff;cursor:pointer">Verify Location</button>' : ''}
          ${can('assets.manage') ? '<button data-fix style="border:1px solid #cbd5e1;border-radius:6px;padding:4px 9px;font-size:12px;background:#fff;cursor:pointer">Correct position</button>' : ''}
        </div>`
      div.querySelector('[data-go]')?.addEventListener('click', () => navigate(`/sites/${s.code}`))
      div.querySelector('[data-verify]')?.addEventListener('click', () => navigate(`/sites/${s.code}?verify=1`))
      div.querySelector('[data-fix]')?.addEventListener('click', () => { m.closePopup(); startPick(s) })
      mk.bindPopup(div, { maxHeight: 340 })
    }
    if (!fitted.current && placed.length) {
      m.fitBounds(L.latLngBounds(placed.map((s) => pos.get(s.code)!)).pad(0.15))
      fitted.current = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sites, hidden, pos, risks, areas, riskOff])

  // marker for the position being picked
  const pickMarker = useRef<L.CircleMarker | null>(null)
  useEffect(() => {
    pickMarker.current?.remove()
    const lat = Number(pick.lat), lon = Number(pick.lon)
    if (picking && pick.lat && pick.lon && Number.isFinite(lat) && Number.isFinite(lon) && map.current) {
      pickMarker.current = L.circleMarker([lat, lon], { radius: 10, color: '#005A9C', weight: 3, fillOpacity: 0.2 }).addTo(map.current)
    }
  }, [pick, picking])

  function startPick(s: MapSite) {
    setErr(null)
    setPicking(s)
    setPick({ lat: s.lat?.toFixed(5) ?? '', lon: s.lon?.toFixed(5) ?? '' })
    if (box.current) box.current.style.cursor = 'crosshair'
  }
  function stopPick() {
    setPicking(null)
    pickMarker.current?.remove()
    if (box.current) box.current.style.cursor = ''
  }
  async function save() {
    if (!picking) return
    setErr(null)
    try {
      await gis.setLocation(picking.code, { lat: Number(pick.lat), lon: Number(pick.lon), source: 'surveyed' })
      stopPick()
      onChanged()
    } catch (e) {
      setErr((e as Error).message)
    }
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_300px]">
      <div className="relative overflow-hidden rounded-xl bg-white shadow-sm ring-1 ring-slate-200">
        <div ref={box} className="h-[calc(100vh-230px)] min-h-[460px] w-full" />
        {picking && (
          <div className="absolute left-1/2 top-3 z-[1000] w-[min(480px,92%)] -translate-x-1/2 rounded-xl bg-white p-3 shadow-lg ring-1 ring-slate-200">
            <div className="flex items-start justify-between">
              <p className="text-[13px] font-semibold text-ink"><Crosshair size={14} className="mr-1 inline" />Position of {picking.name}</p>
              <button type="button" onClick={stopPick} className="text-slate-400 hover:text-slate-600"><X size={16} /></button>
            </div>
            <p className="mt-0.5 text-[11.5px] text-slate-500">Click the exact spot on the map, or type the GPS numbers (e.g. from a WhatsApp location pin).</p>
            <div className="mt-2 flex items-end gap-2">
              <label className="text-[11px] text-slate-500">Latitude<input value={pick.lat} onChange={(e) => setPick({ ...pick, lat: e.target.value })} className="mt-0.5 block w-28 rounded-md border border-slate-200 px-2 py-1 text-[13px] tabular-nums" /></label>
              <label className="text-[11px] text-slate-500">Longitude<input value={pick.lon} onChange={(e) => setPick({ ...pick, lon: e.target.value })} className="mt-0.5 block w-28 rounded-md border border-slate-200 px-2 py-1 text-[13px] tabular-nums" /></label>
              <button type="button" onClick={save} disabled={!pick.lat || !pick.lon}
                className="rounded-md bg-navy px-3 py-1.5 text-[12.5px] font-medium text-white hover:bg-navy/90 disabled:opacity-50">Save as surveyed</button>
            </div>
            {err && <p className="mt-1.5 text-[12px] text-red-600">{err}</p>}
          </div>
        )}
      </div>

      <div className="space-y-4">
        <ImpactLayer map={map} />
        <PipelineNetwork map={map} sites={sites} />
        {can('location.verify') && sites.some((s) => s.verification === 'pending') && (
          <div className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-amber-200">
            <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-amber-600">Locations to review</p>
            <ul>
              {sites.filter((s) => s.verification === 'pending').map((s) => (
                <li key={s.code}>
                  <Link to={`/sites/${s.code}`} className="flex min-h-10 items-center gap-1.5 text-[12.5px] text-slate-700 underline">
                    <MapPin size={13} className="text-amber-500" />{s.name}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Site state</p>
          {counts.map(([k, n]) => (
            <label key={k} className="flex cursor-pointer items-center gap-2 py-1 text-[13px]">
              <input type="checkbox" checked={!hidden.includes(k)} className="h-3.5 w-3.5 accent-navy"
                onChange={() => setHidden(hidden.includes(k) ? hidden.filter((x) => x !== k) : [...hidden, k])} />
              <span className="h-3 w-3 rounded-full" style={{ background: STATE[k].color }} />
              <span className="flex-1 text-slate-700">{STATE[k].label}</span>
              <span className="tabular-nums text-slate-500">{n}</span>
            </label>
          ))}
          <p className="mb-1 mt-3 border-t border-slate-100 pt-3 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Risk type</p>
          {riskError && <p className="text-[12px] text-red-600">Risks could not be loaded: {riskError}</p>}
          {(Object.keys(RISK_LABEL) as RiskType[]).map((t) => (
            <label key={t} className="flex cursor-pointer items-center gap-2 py-0.5 text-[13px]">
              <input type="checkbox" checked={!riskOff.includes(t)} className="h-3.5 w-3.5 accent-navy"
                onChange={() => setRiskOff(riskOff.includes(t) ? riskOff.filter((x) => x !== t) : [...riskOff, t])} />
              <span aria-hidden className={t === 'sensor_data' ? 'w-3 rounded-full text-center text-[9px] font-bold leading-3 text-white' : 'h-1.5 w-3 rounded-full'}
                style={{ background: RISK_COLOR[t] }}>{t === 'sensor_data' ? '!' : ''}</span>
              <span className="flex-1 text-slate-700">{RISK_LABEL[t]}</span>
              <span className="tabular-nums text-slate-500">{risks ? siteCount(t) : '—'}</span>
            </label>
          ))}
          <p className="mt-1 text-[11.5px] text-slate-500">The ring round a site shows its risk types; a faded colour is not confirmed. “!” marks a sensor data issue.</p>
          {unplaced.length > 0 && <p className="mt-1 text-[11.5px] text-amber-700">At risk but not on the map: {unplaced.map((s) => s.name).join(', ')}</p>}
          <div className="mt-3 border-t border-slate-100 pt-3 text-[11.5px] leading-relaxed text-slate-500">
            <p><b>Letters:</b> I intake · W treatment plant · P pump house · R reservoir · S sump · M bulk meter · O office</p>
            <p className="mt-1"><span className="mr-1 inline-block h-3 w-3 rounded-full border-2 border-dashed border-slate-400 align-middle" /> dashed edge = approximate position (village centre)</p>
          </div>
        </div>

        <div className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Positions</p>
          <p className="text-[12.5px] text-slate-600">
            {placed.filter((s) => s.location_source === 'mirrant' || s.location_source === 'surveyed').length} exact ·{' '}
            {placed.filter((s) => s.location_source === 'approximate').length} approximate · {missing.length} not known
          </p>
          {missing.length > 0 && (
            <>
              <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-amber-600">Location needed</p>
              <ul className="mt-1 space-y-1">
                {missing.map((s) => (
                  <li key={s.code} className="flex items-center justify-between gap-2 text-[12.5px]">
                    <span className="flex items-center gap-1.5 text-slate-700"><MapPin size={13} className="text-amber-500" />{s.name}</span>
                    {can('assets.manage') && (
                      <button type="button" onClick={() => startPick(s)} className="rounded-md border border-slate-200 px-2 py-0.5 text-[11.5px] text-slate-600 hover:bg-slate-50">Set</button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>

      <VerificationProgress />
    </div>
  )
}
