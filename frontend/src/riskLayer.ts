/** Spatial risk highlights for the Scheme map (Task 065). */
import L from 'leaflet'
import type { MapRisk, RiskArea, RiskType } from './api'
import { formatIST, timeAgo } from './hooks'

export const RISK_LABEL: Record<RiskType, string> = {
  water_shortage: 'Water shortage', water_quality: 'Water quality', service_interruption: 'Service interruption',
  infrastructure: 'Infrastructure risk', sensor_data: 'Sensor data issues',
}
const COLOR = { critical: '#B91C1C', high: '#DC2626', medium: '#D97706', low: '#CA8A04' }

const esc = (v: string) => v.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const isConfirmed = (r: MapRisk) => r.status === 'confirmed' && !r.outdated
const when = (t: string | null) => (!t ? 'never' : t.length === 10 ? t : `${formatIST(t)} (${timeAgo(t)})`)

export function riskHtml(risks: MapRisk[]): string {
  return risks.map((r) => {
    const tag = r.outdated ? 'Outdated evidence' : r.status === 'confirmed' ? 'Confirmed'
      : r.status === 'sensor' ? 'Missing or faulty data' : 'Not confirmed'
    return `<div style="border-top:1px solid #e2e8f0;margin-top:6px;padding-top:6px;font-size:12px;color:#334155">
      <b>${RISK_LABEL[r.type]}</b> · ${tag}${r.severity ? ` · <span style="color:${COLOR[r.severity]}">${r.severity} severity</span>` : ''}
      <div>${esc(r.reason)}</div>
      <ul style="margin:2px 0;padding-left:16px;list-style:disc;color:#64748b">${r.evidence.map((e) => `<li>${esc(e)}</li>`).join('')}</ul>
      <div style="color:#64748b;font-size:11px">Last updated: ${when(r.updated_at)}</div></div>`
  }).join('')
}

export const RISK_COLOR: Record<RiskType, string> = {
  water_shortage: '#2563EB', water_quality: '#9333EA', service_interruption: '#DB2777', infrastructure: '#92400E',
  sensor_data: '#475569',
}

/** One ring round a site, split into a colour per risk type (faded: not confirmed). Sensor issues are a corner "!". */
export function riskBadges(at: [number, number], risks: MapRisk[]): L.Marker {
  const types = (Object.keys(RISK_COLOR) as RiskType[]).filter((t) => t !== 'sensor_data' && risks.some((r) => r.type === t))
  const step = 360 / types.length
  const gap = types.length > 1 ? 8 : 0
  const parts = types.map((t, i) => {
    const color = RISK_COLOR[t] + (risks.some((r) => r.type === t && isConfirmed(r)) ? '' : '66')
    return `${color} ${i * step}deg ${(i + 1) * step - gap}deg, #fff ${(i + 1) * step - gap}deg ${(i + 1) * step}deg`
  }).join(', ')
  const mask = 'radial-gradient(circle, transparent 13px, #000 14px)'
  const ring = types.length
    ? `<div style="position:absolute;inset:0;border-radius:50%;background:conic-gradient(${parts});-webkit-mask:${mask};mask:${mask}"></div>` : ''
  const sensor = risks.some((r) => r.type === 'sensor_data')
    ? `<div style="position:absolute;top:0;right:0;width:13px;height:13px;border-radius:50%;background:${RISK_COLOR.sensor_data};border:1.5px solid #fff;color:#fff;font:700 9px/13px system-ui;text-align:center">!</div>` : ''
  return L.marker(at, {
    interactive: false, keyboard: false, zIndexOffset: 1,
    icon: L.divIcon({ className: '', html: `<div style="position:relative;width:40px;height:40px">${ring}${sensor}</div>`, iconSize: [40, 40], iconAnchor: [20, 20] }),
  })
}

/** Verified service areas of sites with a confirmed, current supply risk. */
export function riskAreas(areas: RiskArea[], risks: MapRisk[], into: L.LayerGroup) {
  for (const a of areas) {
    const mine = risks.filter((r) => r.site_code === a.site_code && r.type !== 'sensor_data' && isConfirmed(r))
    if (!mine.length) continue
    const color = COLOR[mine[0].severity ?? 'low']
    const villages = a.villages.length ? `Villages: ${esc(a.villages.join(', '))}` : 'No villages recorded'
    L.geoJSON(a.geometry, { style: { color, weight: 2, fillOpacity: 0.18 } })
      .bindPopup(`<b>${esc(a.name ?? a.code)}</b><div style="font-size:12px">Verified service area. ${villages}</div>${riskHtml(mine)}`,
        { maxHeight: 300, minWidth: 240 })
      .addTo(into)
  }
}
