import { session } from './api'

export type Task = { id: string; kind: 'task' | 'inspection' | 'safety'; text: string; frequency: string | null; page: number | null; quote: string | null; source: 'ai' | 'manual'; review_note: string | null }
export type Sop = { id: string; family: string; version: number; title: string; equipment: string; effective_date: string; status: 'draft' | 'submitted' | 'approved' | 'superseded'; purpose: string }
export type SopDetail = Sop & {
  warnings: string[]; extracted_at: string | null; created_by: string; submitted_by: string | null; approved_by: string | null; review_note: string | null
  filename: string; pages: number; tasks: Task[]; links: { id: string; label: string }[]; history: { at: string; actor: string; action: string }[]
}
type Option = { id: string; label: string }
export type Library = { sops: Sop[]; can: { manage: boolean; approve: boolean }; ai: boolean; schemes?: { id: string; name: string }[]; schedules?: Option[]; incidents?: Option[]; devices?: Option[] }
export type Applicable = { id: string; title: string; version: number; tasks: Task[]; done_by?: { acknowledged_by: string; acknowledged_at: string } | null }
export type Sheet = { sop_id: string; done: string[]; acknowledged: boolean; note: string | null }

async function request(path: string, method = 'GET', body?: unknown, file?: File) {
  const res = await fetch(`/api/v1/maintenance/sops${path}`, {
    method, body: file ?? (body ? JSON.stringify(body) : undefined),
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': file ? file.type : 'application/json' },
  })
  if (res.ok) return res
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : (d?.[0]?.msg ?? `Request failed (${res.status})`))
}
const json = <T,>(...a: Parameters<typeof request>) => request(...a).then((r) => r.json() as Promise<T>)

export const sopApi = {
  library: () => json<Library>(''),
  detail: (id: string) => json<SopDetail>(`/${id}`),
  send: (path: string, method: 'POST' | 'PUT' | 'DELETE' = 'POST', body: unknown = {}) => json<{ id?: string }>(path, method, body),
  upload: (fields: Record<string, string>, file: File) => json<{ id: string }>(`?${new URLSearchParams({ ...fields, filename: file.name })}`, 'POST', undefined, file),
  page: (id: string, page: number) => json<{ text: string }>(`/${id}/pages/${page}`),
  openFile: async (id: string) => window.open(URL.createObjectURL(await (await request(`/${id}/file`)).blob()), '_blank'),
  applicable: (query: string) => json<Applicable[]>(`/applicable?${query}`),
  completeWork: (scheduleId: string, body: unknown) => json<{ record_ref: string }>(`/maintenance/${scheduleId}`, 'POST', body),
  completeOrder: (ref: string, checklists: Sheet[]) => json<unknown>(`/work-orders/${ref}`, 'POST', { checklists }),
}
