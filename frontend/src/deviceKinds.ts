import type { DeviceListRow, LatestRow, TagRow } from './api'

export type DeviceKind = 'station' | 'analyser' | 'flowmeter' | 'level'

export const KIND_LABEL: Record<DeviceKind, string> = {
  station: 'Pump stations & plant',
  analyser: 'Water quality analysers',
  flowmeter: 'Flowmeters',
  level: 'Level sensors',
}

/** Device type as Mirrant names it on its Devices page. */
export function mirrantType(t: string | null): string {
  if (!t) return '—'
  if (t === 'generic01') return 'Piezometer'
  if (t.startsWith('flowmeter')) return 'Flowmeter'
  if (t.startsWith('custom_sections')) return 'Custom Sections'
  return t
}

/** Mirrant page type plus tags decide how a device is shown. */
export function deviceKind(d: Pick<DeviceListRow, 'vendor_device_type' | 'name'>, tags?: { tag_code?: string; code?: string }[]): DeviceKind {
  if (d.vendor_device_type === 'generic01') return 'level'
  if (d.vendor_device_type?.startsWith('flowmeter')) return 'flowmeter'
  const codes = (tags ?? []).map((t) => t.tag_code ?? t.code)
  if (codes.includes('CHLORINE') || /analy[sz]er/i.test(d.name)) return 'analyser'
  return 'station'
}

/** Mirrant-style section tabs for a device's tags (Analog Data, Flowmeter 1, Pump Status, Energy Meter 1, ...). */
export function mirrantSections(tags: TagRow[]): { key: string; label: string; tags: TagRow[] }[] {
  const order: string[] = []
  const map = new Map<string, TagRow[]>()
  const put = (label: string, t: TagRow) => {
    if (!map.has(label)) {
      map.set(label, [])
      order.push(label)
    }
    map.get(label)!.push(t)
  }
  const sorted = [...tags].sort((a, b) => a.code.localeCompare(b.code, undefined, { numeric: true }))
  for (const t of sorted) {
    const c = t.code
    let m: RegExpMatchArray | null
    if (['PH', 'TURBIDITY', 'CHLORINE'].includes(c)) put('Water quality', t)
    else if (['FLOW_RATE', 'TOTALIZER', 'HOURLY_VOLUME', 'DAILY_VOLUME'].includes(c)) put('Flowmeter', t)
    else if (c === 'LEVEL' || t.quantity === 'level' || t.quantity === 'pressure') put('Analog Data', t)
    else if ((m = c.match(/^FM(\d)_/))) put(`Flowmeter ${m[1]}`, t)
    else if (/^P\d_(STATUS|TRIP)$/.test(c)) put('Pump Status', t)
    else if (/^P\d_(TODAY_)?RUN_HOURS$/.test(c)) put('Pump Run Hours', t)
    else if ((m = c.match(/^EM(\d)_/))) put(`Energy Meter ${m[1]}`, t)
    else if (c.startsWith('STATION_')) put('Total Energy', t)
    else if (/^D\d\d$/.test(c)) put('Digital Inputs', t)
    else put('Other', t)
  }
  const rank = (l: string) =>
    ['Water quality', 'Analog Data', 'Flowmeter', 'Flowmeter 1', 'Flowmeter 2', 'Pump Status', 'Pump Run Hours', 'Total Energy'].indexOf(l)
  order.sort((a, b) => {
    const ra = rank(a), rb = rank(b)
    if (ra !== -1 || rb !== -1) return (ra === -1 ? 99 : ra) - (rb === -1 ? 99 : rb) || a.localeCompare(b)
    return a.localeCompare(b, undefined, { numeric: true })
  })
  return order.map((label) => ({ key: label, label, tags: map.get(label)! }))
}

export function latestByDevice(rows: LatestRow[]): Map<string, LatestRow[]> {
  const m = new Map<string, LatestRow[]>()
  for (const r of rows) m.set(r.device_code, [...(m.get(r.device_code) ?? []), r])
  return m
}
