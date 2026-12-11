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
  as_of: string | null
  data_mode: 'export' | 'live'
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

export type DeviceListRow = DeviceRow & {
  has_sample: boolean
  all_sample: boolean
  site_code: string
  site_name: string
  site_type: string
  tags_with_data: number
  last_data_at: string | null
  open_issues: number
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

export type LatestRow = {
  site_code: string
  site_type: string
  device_code: string
  vendor_device_id: string | null
  tag_code: string
  name: string
  quantity: string
  unit: string | null
  kind: string
  range_min: number | null
  range_max: number | null
  ts: string | null
  value: number | null
  quality?: number | null
}

export type SeriesPoint = { t: string; v: number | null; min?: number; max?: number }

export type Series = {
  tag: Pick<TagRow, 'code' | 'name' | 'unit' | 'kind' | 'quantity' | 'range_min' | 'range_max'> & { last_ts: string | null }
  start: string
  end: string
  bucket_seconds: number | null
  points: SeriesPoint[]
}

// ---------------------------------------------------------------- session token
const TOKEN_KEY = 'wg.token'
export const session = {
  token: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const t = session.token()
  return t ? { ...extra, Authorization: `Bearer ${t}` } : extra
}

async function check(res: Response): Promise<Response> {
  if (res.ok) return res
  const b = await res.json().catch(() => ({}))
  if (res.status === 401 && session.token()) {
    session.clear()
    window.dispatchEvent(new Event('wg:signed-out'))
  }
  throw new Error(typeof b.detail === 'string' ? b.detail : `${res.status} ${res.statusText}`)
}

async function get<T>(path: string): Promise<T> {
  const res = await check(await fetch(path, { headers: authHeaders() }))
  return res.json() as Promise<T>
}

/** Download a file from the API (a plain link cannot carry the sign-in token). */
export async function download(path: string, fallbackName: string): Promise<void> {
  const res = await check(await fetch(path, { headers: authHeaders() }))
  const name = /filename="?([^"]+)"?/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? fallbackName
  const url = URL.createObjectURL(await res.blob())
  const a = Object.assign(document.createElement('a'), { href: url, download: name })
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const enc = encodeURIComponent

export const api = {
  health: () => get<Health>('/api/health'),
  summary: () => get<Summary>('/api/v1/summary'),
  sites: () => get<SiteRow[]>('/api/v1/sites'),
  site: (code: string) => get<SiteDetail>(`/api/v1/sites/${enc(code)}`),
  tags: (deviceCode: string) => get<TagRow[]>(`/api/v1/devices/${enc(deviceCode)}/tags`),
  latest: () => get<LatestRow[]>('/api/v1/latest'),
  devices: () => get<DeviceListRow[]>('/api/v1/devices'),
  device: (code: string) => get<DeviceListRow>(`/api/v1/devices/${enc(code)}`),
  series: (deviceCode: string, tagCode: string, hours: number) =>
    get<Series>(`/api/v1/devices/${enc(deviceCode)}/tags/${enc(tagCode)}/series?hours=${hours}`),
}

// ---------------------------------------------------------------- data quality (DATA-04 / DATA-07)

export type Issue = {
  id: string
  rule_code: string
  rule_name: string
  severity: 'critical' | 'warning' | 'info'
  status: 'open' | 'acknowledged' | 'resolved'
  assigned_to: string | null
  started_at: string | null
  ended_at: string | null
  detail: Record<string, unknown>
  created_at: string
  updated_at: string
  last_evaluated_at: string | null
  tag_code: string | null
  tag_name: string | null
  unit: string | null
  device_code: string | null
  device_name: string | null
  vendor_device_id: string | null
  site_code: string | null
  site_name: string | null
  events?: { at: string; actor: string; action: string; note: string | null }[]
}

export type QualitySummary = {
  by_severity: { severity: string; n: number }[]
  by_rule: { rule_code: string; name: string; severity: string; n: number }[]
  by_status: { status: string; n: number }[]
  completeness: { avg: number | null; tags: number; below_95: number; as_of: string | null }
  rejected: { total: number; open: number }
  imports: { files: number; done: number; skipped: number; rows_read: number; rows_stored: number; rows_rejected: number }
  last_run: { at: string; detail: Record<string, unknown> } | null
}

export type RejectedRow = {
  id: number
  row_no: number
  raw: string
  reason_code: string
  status: 'open' | 'corrected' | 'ignored'
  corrected_ts: string | null
  corrected_value: number | null
  resolved_by: string | null
  resolved_at: string | null
  note: string | null
  file_name: string
  batch_id: string
  tag_code: string | null
  device_code: string | null
}

export type ImportBatch = {
  id: string
  file_name: string
  file_sha256: string
  status: string
  skipped_reason: string | null
  rows_read: number
  rows_loaded: number
  rows_bad: number
  first_ts: string | null
  last_ts: string | null
  parser_version: string | null
  schema_version: string | null
  finished_at: string | null
  tag_code: string | null
  device_code: string | null
  evidence_uri: string | null
}

export type CompletenessRow = {
  site_code: string
  site_name: string
  device_code: string
  tag_code: string
  name: string
  completeness: number
  gaps: number
  missing_hours: number
  first_ts: string
  last_ts: string
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await check(await fetch(path, {
    method, headers: authHeaders({ 'Content-Type': 'application/json' }), body: body === undefined ? undefined : JSON.stringify(body),
  }))
  return (res.status === 204 ? undefined : res.json()) as Promise<T>
}

function qs(params: Record<string, string | undefined>) {
  const p = Object.entries(params).filter(([, v]) => v)
  return p.length ? '?' + p.map(([k, v]) => `${k}=${enc(v!)}`).join('&') : ''
}

export const qa = {
  summary: () => get<QualitySummary>('/api/v1/quality/summary'),
  issues: (f: { status?: string; severity?: string; rule?: string; site?: string }) => get<Issue[]>(`/api/v1/quality/issues${qs(f)}`),
  issue: (id: string) => get<Issue>(`/api/v1/quality/issues/${id}`),
  act: (id: string, body: { action: string; assigned_to?: string; note?: string }) =>
    send<Issue>('PATCH', `/api/v1/quality/issues/${id}`, body),
  rejected: (status?: string) => get<RejectedRow[]>(`/api/v1/quality/rejected${qs({ status })}`),
  replay: (id: number, body: { ts: string; value: number; note?: string }) =>
    send<{ id: number; status: string }>('POST', `/api/v1/quality/rejected/${id}/replay`, body),
  ignore: (id: number, body: { note?: string }) =>
    send<{ id: number; status: string }>('POST', `/api/v1/quality/rejected/${id}/ignore`, body),
  imports: () => get<ImportBatch[]>('/api/v1/imports'),
  completeness: () => get<CompletenessRow[]>('/api/v1/quality/completeness'),
  exportUrl: (device: string, tag: string, hours: number) => `/api/v1/devices/${enc(device)}/tags/${enc(tag)}/export.csv?hours=${hours}`,
}

// ---------------------------------------------------------------- incidents (workflow)
export type IncidentStatus = 'open' | 'assigned' | 'in_progress' | 'pending_approval' | 'closed'
export type IncidentSeverity = 'low' | 'medium' | 'high' | 'critical'

export type Incident = {
  id: string
  ref: string
  title: string
  description: string | null
  category: string
  severity: IncidentSeverity
  status: IncidentStatus
  reported_by: string
  assigned_to: string | null
  due_at: string | null
  resolution: string | null
  resolved_by: string | null
  approved_by: string | null
  created_at: string
  updated_at: string
  closed_at: string | null
  quality_issue_id: string | null
  site_code: string | null
  site_name: string | null
  device_code: string | null
  device_name: string | null
  evidence_count: number
  events?: { at: string; actor: string; action: string; from_status: string | null; to_status: string | null; note: string | null }[]
  evidence?: { id: number; at: string; actor: string; kind: string; description: string; url: string | null }[]
}

export type NewIncident = {
  title: string
  description?: string
  category: string
  severity: IncidentSeverity
  site_code?: string
  device_code?: string
  quality_issue_id?: string
  assigned_to?: string
}

export const incidents = {
  list: (f: { status?: string; site?: string; assigned_to?: string } = {}) => get<Incident[]>(`/api/v1/incidents${qs(f)}`),
  get: (id: string) => get<Incident>(`/api/v1/incidents/${enc(id)}`),
  create: (body: NewIncident) => send<Incident>('POST', '/api/v1/incidents', body),
  act: (id: string, body: { action: string; note?: string; assigned_to?: string; resolution?: string }) =>
    send<Incident>('POST', `/api/v1/incidents/${enc(id)}/actions`, body),
  evidence: (id: string, body: { kind: string; description: string; url?: string }) =>
    send<Incident>('POST', `/api/v1/incidents/${enc(id)}/evidence`, body),
}

// ---------------------------------------------------------------- login, users and roles

export type Permission =
  | 'incident.create' | 'incident.work' | 'incident.assign' | 'incident.approve'
  | 'quality.acknowledge' | 'quality.manage' | 'users.manage'

export type Me = {
  id: string
  username: string
  full_name: string
  role: string
  role_name: string
  must_change_password: boolean
  permissions: Permission[]
}

export type Role = { code: string; name: string; description: string; permissions: Permission[] }
export type Person = { username: string; full_name: string; role: string }
export type UserRow = {
  id: string
  username: string
  full_name: string
  email: string | null
  phone: string | null
  role: string
  active: boolean
  must_change_password: boolean
  locked: boolean | null
  last_login_at: string | null
  created_by: string | null
  created_at: string
}

export const auth = {
  login: (username: string, password: string) => send<{ token: string; user: Me }>('POST', '/api/v1/auth/login', { username, password }),
  me: () => get<Me>('/api/v1/auth/me'),
  logout: () => send<void>('POST', '/api/v1/auth/logout'),
  changePassword: (current_password: string, new_password: string) =>
    send<void>('POST', '/api/v1/auth/password', { current_password, new_password }),
}

export const users = {
  directory: () => get<Person[]>('/api/v1/users/directory'),
  roles: () => get<Role[]>('/api/v1/roles'),
  list: () => get<UserRow[]>('/api/v1/users'),
  create: (body: { username: string; full_name: string; role: string; password: string; email?: string; phone?: string }) =>
    send<UserRow>('POST', '/api/v1/users', body),
  update: (id: string, body: Partial<{ full_name: string; role: string; active: boolean; email: string; phone: string; password: string }>) =>
    send<UserRow>('PATCH', `/api/v1/users/${id}`, body),
}
