import { download, session } from './api'

export type Seasonal = {
  id: string; season: 'pre_monsoon' | 'post_monsoon'; year: number; window_start: string; window_end: string; due_date: string
  status: 'scheduled' | 'submitted' | 'verified' | 'rejected'; state: 'completed' | 'pending' | 'overdue' | 'upcoming'
  data_source: 'sensor' | 'manual' | null; level: number | null; level_unit: string | null; measured_at: string | null
  availability_mld: number | null; observations: string | null; filename: string | null; official_level: number | null; official_mld: number | null
  official_ref: string | null; decision_note: string | null; submitted_by: string | null; decided_by: string | null
  sensor_reading: { value: number; ts: string; unit: string; label: string } | null
}
export type SeasonalOverview = {
  assessments: Seasonal[]
  comparisons: { year: number; pre_mld: number | null; post_mld: number | null; change_mld: number | null; change_pct: number | null; level_note: string
    level_change: number | null; pre_level: number | null; post_level: number | null; pre_unit: string | null; post_unit: string | null; level_basis: 'height' | 'depth' | null }[]
  sensor: { label: string; basis: 'height' | 'depth'; note: string; mapped_by: string } | null
  eligible_sensors: { id: string; label: string; unit: string }[]
}

type SensorStats = { average: number; min: number; max: number; days: number } | null
type TestStats = { average: number; count: number } | null
export type QualityComparison = {
  minimum_days: number
  years: {
    year: number
    sensors: { parameter: string; unit: string | null; sensor: string | null; pre: SensorStats; post: SensorStats; change: number | null; worse: boolean }[]
    tests: { parameter: string; unit: string; source: string; pre_monsoon: TestStats; post_monsoon: TestStats }[]
  }[]
}

async function call(path: string, init: RequestInit = {}): Promise<unknown> {
  const headers = { ...(init.headers as Record<string, string>), Authorization: `Bearer ${session.token()}` }
  const res = await fetch(`/api/v1/sources${path}`, { ...init, headers })
  if (res.ok) return res.json()
  const body = await res.json().catch(() => ({}))
  throw new Error(typeof body.detail === 'string' ? body.detail : (body.detail?.[0]?.msg ?? `${res.status} ${res.statusText}`))
}
const post = (path: string, body: unknown) => call(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const seasonalApi = {
  overview: (id: string) => call(`/${id}/seasonal`) as Promise<SeasonalOverview>,
  quality: (id: string) => call(`/${id}/seasonal/quality`) as Promise<QualityComparison>,
  schedule: (id: string, body: unknown) => post(`/${id}/seasonal`, body),
  mapSensor: (id: string, body: unknown) => post(`/${id}/sensor`, body),
  review: (seasonalId: string, body: unknown) => post(`/seasonal/${seasonalId}/review`, body),
  submit: (seasonalId: string, fields: Record<string, string>, file?: File) => {
    const query = new URLSearchParams(Object.entries(fields).filter(([, v]) => v !== ''))
    if (file) query.set('filename', file.name)
    return call(`/seasonal/${seasonalId}/readings?${query}`, { method: 'POST', body: file, headers: file ? { 'Content-Type': file.type } : {} })
  },
  file: (seasonalId: string, name: string) => download(`/api/v1/sources/inspections/${seasonalId}/file`, name),
}

export type Workspace = {
  source: { required_mld: number | null; required_ref: string | null; shortages_checked_on: string | null }
  evaluation: {
    level: 'high' | 'medium' | 'low' | 'insufficient'; reasons: string[]; factors: Record<string, number | string | null>
    missing: { key: string; text: string }[]
    evidence: { rule_set: string | null; inspection: string | null; shortages: string[]; seasonal: string | null }
  }
  current_assessment_id: string | null
  sensor: { label: string; basis: 'height' | 'depth'; unit: string; mapped_by: string } | null
  suggested_sensors: { id: string; label: string; unit: string; why: string[] }[]
  history: { latest: { value: number; ts: string } | null; months: { month: string; low: number; high: number; readings: number }[] }
  incidents: { id: string; ref: string; title: string; confirmed_cause: string; started_on: string; ended_on: string }[]
}
export type CalendarEntry = {
  id: string; scheme_id: string; season: 'pre_monsoon' | 'post_monsoon'; start_month: number; start_day: number; end_month: number; end_day: number
  due_days: number; approval_reference: string; status: 'draft' | 'approved'; created_by: string
}
const put = (path: string, body: unknown) => call(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const automationApi = {
  workspace: (id: string) => call(`/${id}/workspace`) as Promise<Workspace>,
  refresh: (id: string) => post(`/${id}/refresh`, {}),
  requirement: (id: string, body: unknown) => put(`/${id}/requirement`, body),
  checkShortages: (id: string) => post(`/${id}/shortage-check`, {}),
  fromIncident: (id: string, body: unknown) => post(`/${id}/shortage-from-incident`, body),
  calendar: () => call('/calendar') as Promise<CalendarEntry[]>,
  addCalendar: (body: unknown) => post('/calendar', body),
  approveCalendar: (entryId: string) => post(`/calendar/${entryId}/approve`, {}),
}
