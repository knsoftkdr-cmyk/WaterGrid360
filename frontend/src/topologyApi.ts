import { session } from './api'

export type Place = { name: string; registered: boolean; lat: number | null; lon: number | null; approximate: boolean; other_supply: string[] }
export type Incomplete = { code: string; from: string | null; to: string | null; reason: string }
export type Impact = {
  incident: string; open: boolean; category: string; origin: Place | null; downstream: Place[]; villages: string[]; valves: string[]
  incomplete: Incomplete[]; geometry: { label: string; shape: GeoJSON.Geometry }[]
}
export type Topology = { links: { from: string; to: string; sources: string[]; pipes: string[] }[]; incomplete: Incomplete[] }

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`/api/v1${path}`, { headers: { Authorization: `Bearer ${session.token()}` } })
  if (!res.ok) throw new Error(`Could not load the network (${res.status})`)
  return res.json()
}

export const topologyApi = {
  overview: () => get<Topology>('/map/topology'),
  impact: (ref: string) => get<Impact>(`/incidents/${encodeURIComponent(ref)}/impact`),
}
