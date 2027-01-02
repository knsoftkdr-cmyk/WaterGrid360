import { download, session } from './api'

export type Part = { id: string; code: string; name: string; category: string; unit: string; location: string; compatible: string | null; quantity: number; min_stock: number; active: boolean; scheme_id: string; stock: 'ok' | 'low' | 'out'; devices: string[] }
export type SpareRequest = { id: string; ref: string; part_id: string; code: string; name: string; unit: string; quantity: number; purpose: string; note: string; status: 'pending' | 'approved' | 'rejected' | 'issued'; requested_by: string; requested_at: string; decided_by: string | null; decision_note: string | null; issued_by: string | null; received_by: string | null; in_stock: number; returned: number; reference: string | null }
export type Txn = { id: number; code: string; name: string; unit: string; kind: string; quantity: number; previous: number; remaining: number; requested_by: string | null; approved_by: string | null; issued_by: string | null; received_by: string | null; actor: string; at: string; note: string | null; request: string | null; purpose: string | null; reference: string | null }
type Option = { id: string; label: string }
export type Inventory = { parts: Part[]; requests: SpareRequest[]; history: Txn[]; options: { schemes: { id: string; name: string }[]; devices: Option[]; incident: Option[]; schedule: Option[]; unit: Option[] }; can: { request: boolean; manage: boolean; approve: boolean }; ai: boolean; me: string }
export type PreviewRow = Record<string, unknown> & { row: number; name: string; category: string; unit: string; quantity: string; min_stock: string; location: string; compatible: string; errors: string[] }

const BASE = '/api/v1/maintenance/spares'
async function call<T>(path: string, method = 'GET', body?: unknown, file?: File): Promise<T> {
  const res = await fetch(BASE + path, { method, body: file ?? (body ? JSON.stringify(body) : undefined),
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': file ? file.type || 'application/octet-stream' : 'application/json' } })
  if (res.ok) return res.json()
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : (d?.[0]?.msg ?? `Request failed (${res.status})`))
}

export const spareApi = {
  all: () => call<Inventory>(''),
  send: (path: string, body: unknown, method = 'POST') => call<unknown>(path, method, body),
  preview: (schemeId: string, file: File) => call<PreviewRow[]>(`/import/preview?${new URLSearchParams({ scheme_id: schemeId, filename: file.name })}`, 'POST', undefined, file),
  context: (query: string) => call<{ parts: Part[]; requests: SpareRequest[] }>(`/context?${query}`),
  planned: () => call<SpareRequest[]>('/planned'),
  availability: () => call<Record<string, { parts: number; in_stock: number }>>('/availability'),
  download: (path: string, name: string) => download(BASE + path, name),
}
