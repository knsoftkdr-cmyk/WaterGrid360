import { session } from './api'

export type Feature = {
  id: string; kind: 'pipeline' | 'valve' | 'service_area'; code: string; name: string | null; geometry: GeoJSON.Geometry
  length_m: number | null; from_name: string | null; to_name: string | null; served_by: string | null; pipe_code: string | null
  area_code: string | null; area_name: string | null; villages: string[]; material: string | null; diameter_mm: number | null
  source: 'survey' | 'manual'; source_ref: string; note: string | null; status: 'pending' | 'verified'; created_by: string
  from_gap_m: number | null; to_gap_m: number | null; valves: string[] | null
}

async function call(path: string, body?: unknown): Promise<unknown> {
  const res = await fetch(`/api/v1/map/network${path}`, {
    method: body ? 'POST' : 'GET',
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.ok) return res.json()
  const data = await res.json().catch(() => ({}))
  throw new Error(typeof data.detail === 'string' ? data.detail : (data.detail?.[0]?.msg ?? `${res.status} ${res.statusText}`))
}

export const pipelineApi = {
  list: () => call('') as Promise<Feature[]>,
  draw: (body: unknown) => call('', body),
  import: (body: unknown) => call('/import', body) as Promise<{ added: number; skipped_existing: string[] }>,
  remove: (id: string) => call(`/${id}/delete`, {}),
  review: (ids: string[], action: 'verify' | 'reject' | 'retire', note?: string) => call('/review', { ids, action, note }),
}
