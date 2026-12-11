// Typed client for the WaterGrid 360 API. All calls go to same-origin /api (proxied in dev).

export type Health = {
  status: 'ok' | 'degraded'
  version: string
  env: string
  database: { ok: boolean; postgres?: string; postgis?: string; migrated?: boolean; error?: string }
}

export type Summary = {
  sites: number
  devices: number
  tags: number
  stale_devices: number
  open_quality_issues: number
}

export type SiteRow = {
  code: string
  name: string
  name_te: string | null
  site_type: string
  status: string
  device_count: number
  tag_count: number
  last_data_at: string | null
}

export type DeviceRow = {
  code: string
  name: string
  vendor_device_id: string | null
  vendor_device_type: string | null
  status: string
  last_calibration_on: string | null
  notes: string | null
  tag_count: number
}

export type SiteDetail = Omit<SiteRow, 'device_count' | 'tag_count' | 'last_data_at'> & {
  notes: string | null
  lat: number | null
  lon: number | null
  aliases: string[]
  devices: DeviceRow[]
}

export type TagRow = {
  code: string
  name: string
  quantity: string
  unit: string | null
  kind: string
  range_min: number | null
  range_max: number | null
  last_ts: string | null
  last_value: number | null
  last_quality: number | null
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => get<Health>('/api/health'),
  summary: () => get<Summary>('/api/v1/summary'),
  sites: () => get<SiteRow[]>('/api/v1/sites'),
  site: (code: string) => get<SiteDetail>(`/api/v1/sites/${encodeURIComponent(code)}`),
  tags: (deviceCode: string) => get<TagRow[]>(`/api/v1/devices/${encodeURIComponent(deviceCode)}/tags`),
}
