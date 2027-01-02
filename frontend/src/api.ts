// Typed client for the WaterGrid 360 API. All calls go to same-origin /api (proxied in dev).

export type Health = {
  status: 'ok' | 'degraded'
  version: string
  env: string
  database: { ok: boolean; postgres?: string; postgis?: string; migrated?: boolean; error?: string }
}

export type Usage = {
  devices: number
  alert_rules: { total: number; enabled: number } | null
  reports: number | null
  contacts: number | null
  sms: number | null
  email: number | null
  widgets: number | null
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

export type SeriesPoint = { t: string; v: number | null; min?: number; max?: number; q?: number }

export type Series = {
  tag: Pick<TagRow, 'code' | 'name' | 'unit' | 'kind' | 'quantity' | 'range_min' | 'range_max'> & { last_ts: string | null }
  start: string
  end: string
  bucket_seconds: number | null
  points: SeriesPoint[]
}

export type NtuSamples = { samples: { id: string; t: string; v: number }[]; cursor: string | null; skipped: number }

// ---------------------------------------------------------------- session token
const TOKEN_KEY = 'wg.token'
export const session = {
  token: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => { forgetOffline(); localStorage.setItem(TOKEN_KEY, t) },
  clear: () => { forgetOffline(); localStorage.removeItem(TOKEN_KEY) },
}

// The few replies needed to open a site and capture its location without internet. Removed on sign-out.
const OFFLINE = 'wg.offline:'
const OFFLINE_PATHS = /^\/api\/v1\/(auth\/me|sites|map\/sites|sites\/[^/?]+|sites\/[^/?]+\/location-verifications)$/
function forgetOffline() {
  Object.keys(localStorage).filter((k) => k.startsWith(OFFLINE)).forEach((k) => localStorage.removeItem(k))
}

export class HttpError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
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
  throw new HttpError(res.status, typeof b.detail === 'string' ? b.detail : `${res.status} ${res.statusText}`)
}

async function get<T>(path: string): Promise<T> {
  const keep = OFFLINE_PATHS.test(path)
  let reply: Response
  try {
    reply = await fetch(path, { headers: authHeaders() })
  } catch (e) {
    const saved = keep ? localStorage.getItem(OFFLINE + path) : null
    if (saved) return JSON.parse(saved) as T
    throw e
  }
  const data = await (await check(reply)).json()
  if (keep) {
    try {
      localStorage.setItem(OFFLINE + path, JSON.stringify(data))
    } catch {
      /* storage full: this page will simply not be available offline */
    }
  }
  return data as T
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

export type DateRange = { start: string; end: string }
const rangeQs = (r?: DateRange) => (r ? `&start=${encodeURIComponent(r.start)}&end=${encodeURIComponent(r.end)}` : '')

export const api = {
  activity: () => get<{ at: string; actor: string; action: string; entity: string; entity_id: string | null }[]>('/api/v1/activity'),
  health: () => get<Health>('/api/health'),
  summary: () => get<Summary>('/api/v1/summary'),
  usage: () => get<Usage>('/api/v1/usage'),
  myProfile: () => get<{ full_name: string; username: string; role_name: string; email: string | null; phone: string | null }>('/api/v1/auth/profile'),
  saveMyPhone: (phone: string) => send<{ phone: string | null }>('PUT', '/api/v1/auth/profile', { phone }),
 
  sites: () => get<SiteRow[]>('/api/v1/sites'),
  site: (code: string) => get<SiteDetail>(`/api/v1/sites/${enc(code)}`),
  tags: (deviceCode: string) => get<TagRow[]>(`/api/v1/devices/${enc(deviceCode)}/tags`),
  latest: () => get<LatestRow[]>('/api/v1/latest'),
  latestAt: (iso: string) => get<LatestRow[]>(`/api/v1/latest?at=${encodeURIComponent(iso)}`),
  /** Valid NTU samples newer than `after` (the previous cursor); without it, the latest few. */
  ntuSamples: (deviceCode: string, tagCode: string, after?: string | null) =>
    get<NtuSamples>(`/api/v1/devices/${enc(deviceCode)}/tags/${enc(tagCode)}/samples${after ? `?after=${enc(after)}` : ''}`),
  devices: () => get<DeviceListRow[]>('/api/v1/devices'),
  device: (code: string) => get<DeviceListRow>(`/api/v1/devices/${enc(code)}`),
  series: (deviceCode: string, tagCode: string, hours: number, range?: DateRange, step: 'raw' | 'hourly' | 'daily' = 'raw') =>
    get<Series>(`/api/v1/devices/${enc(deviceCode)}/tags/${enc(tagCode)}/series?hours=${hours}${rangeQs(range)}${step === 'raw' ? '' : `&${step}=true`}`),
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
  exportUrl: (device: string, tag: string, hours: number, range?: DateRange) => `/api/v1/devices/${enc(device)}/tags/${enc(tag)}/export.csv?hours=${hours}${rangeQs(range)}`,
}

// ---------------------------------------------------------------- incidents (workflow)
export type IncidentStatus = 'open' | 'assigned' | 'in_progress' | 'pending_approval' | 'closed'
export type IncidentSeverity = 'low' | 'medium' | 'high' | 'critical'

export type WorkOrder = {
  id: string; ref: string; task: string; assigned_to: string | null; due_at: string | null
  status: 'open' | 'done' | 'cancelled'; created_by: string; created_at: string
  done_by: string | null; done_at: string | null; done_note: string | null
  equipment_control: boolean; approval_status: 'pending' | 'approved' | 'rejected' | null
  approved_by: string | null; approved_at: string | null; approval_note: string | null
}

export type EscalationState = {
  level: number; level_name: string; stopped: boolean; next_level_name: string | null; next_at: string | null
  next_reason: 'response' | 'resolution' | null; can_escalate: boolean
}
export type EscalationStep = {
  id: number; level: number; level_name: string | null; reason: 'response' | 'resolution' | 'manual'; cycle: number
  escalated_by: string | null; owner: string | null; note: string | null; notified: string[]; created_at: string
}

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
  confirmed_cause: string | null
  ai_verdict: 'correct' | 'partly' | 'wrong' | null
  /** false until migration 0041 is on the database: the confirmed-cause box stays hidden */
  cause_field: boolean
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
  evidence?: {
    id: number; at: string; actor: string; kind: string; description: string; url: string | null
    filename: string | null; content_type: string | null; size_bytes: number | null
  }[]
  work_orders?: WorkOrder[]
  escalation_level: number
  acknowledged_by: string | null
  acknowledged_at: string | null
  escalation?: EscalationState
  escalations?: EscalationStep[]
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

export type ClosureCheck = {
  status: 'normal' | 'not_normal' | 'no_data' | 'not_linked'; message: string
  fix_at: string | null; value: number | null; data_until: string | null
}

export const incidents = {
  list: (f: { status?: string; site?: string; assigned_to?: string } = {}) => get<Incident[]>(`/api/v1/incidents${qs(f)}`),
  get: (id: string) => get<Incident>(`/api/v1/incidents/${enc(id)}`),
  create: (body: NewIncident) => send<Incident>('POST', '/api/v1/incidents', body),
  act: (id: string, body: { action: string; note?: string; assigned_to?: string; resolution?: string; confirmed_cause?: string; ai_verdict?: string }) =>
    send<Incident>('POST', `/api/v1/incidents/${enc(id)}/actions`, body),
  closureCheck: (id: string) => get<ClosureCheck>(`/api/v1/incidents/${enc(id)}/closure-check`),
  evidence: (id: string, body: { kind: string; description: string; url?: string }) =>
    send<Incident>('POST', `/api/v1/incidents/${enc(id)}/evidence`, body),
  /** Upload a photo or PDF; the request body is the file itself. */
  uploadEvidence: async (id: string, file: File, description: string, kind = 'photo') => {
    const q = `description=${enc(description)}&filename=${enc(file.name)}&kind=${enc(kind)}`
    const res = await check(await fetch(`/api/v1/incidents/${enc(id)}/evidence/file?${q}`, {
      method: 'POST', headers: authHeaders({ 'Content-Type': file.type || 'application/octet-stream' }), body: file,
    }))
    return (await res.json()) as Incident
  },
  /** The stored file as a local object URL (images cannot send the sign-in header themselves). */
  evidenceUrl: async (evidenceId: number) => {
    const res = await check(await fetch(`/api/v1/evidence/${evidenceId}/file`, { headers: authHeaders() }))
    return URL.createObjectURL(await res.blob())
  },
  escalate: (id: string, from_level: number, note: string) =>
    send<Incident>('POST', `/api/v1/incidents/${enc(id)}/escalate`, { from_level, note }),
  decideEquipment: (woId: string, approve: boolean, note?: string) =>
    send<Incident>('POST', `/api/v1/work-orders/${enc(woId)}/approval`, { approve, note }),
  addWorkOrder: (id: string, body: { task: string; assigned_to?: string; due_at?: string; equipment_control?: boolean }) =>
    send<Incident>('POST', `/api/v1/incidents/${enc(id)}/work-orders`, body),
  finishWorkOrder: (woId: string, status: 'done' | 'cancelled', note?: string) =>
    send<Incident>('POST', `/api/v1/work-orders/${enc(woId)}/finish`, { status, note }),
}

// ---------------------------------------------------------------- citizen complaints
export type ComplaintCategory = 'no_supply' | 'low_pressure' | 'water_quality' | 'leakage' | 'pipe_damage' | 'overflow' | 'other'
export type ComplaintStatus = 'new' | 'assigned' | 'in_progress' | 'resolved' | 'rejected'

/** Public (citizen) calls. They send no staff sign-in and never touch the staff session, even on a 401. */
async function pub<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
  const res = await fetch(path, {
    method, headers: body === undefined ? headers : { 'Content-Type': 'application/json', ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? 'Please check the details you entered.' : `${res.status}`)
  return data as T
}
export type PublicForm = { enabled: boolean; token: string; max_photos: number; max_photo_mb: number; categories: ComplaintCategory[] }
export type NewComplaint = {
  name: string; mobile: string; village: string; category: ComplaintCategory; description: string
  latitude?: number; longitude?: number; consent: boolean; language: 'en' | 'te'; form_token: string; website: string
}
export type PublicComplaint = {
  ref: string; category: ComplaintCategory; village: string; description: string; status: ComplaintStatus
  created_at: string; updated_at: string; resolution_note: string | null; photos: number
  events: { at: string; code: string; note: string | null }[]
}
export const citizen = {
  form: () => pub<PublicForm>('GET', '/api/v1/public/form'),
  submit: (body: NewComplaint) => pub<{ ref: string; upload_token: string; max_photos: number }>('POST', '/api/v1/public/complaints', body),
  photo: async (ref: string, token: string, file: File) => {
    const res = await fetch(`/api/v1/public/complaints/${enc(ref)}/photos`, { method: 'POST', headers: { 'X-Upload-Token': token, 'Content-Type': file.type }, body: file })
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `${res.status}`)
  },
  track: (ref: string, mobile: string) => pub<PublicComplaint>('POST', '/api/v1/public/track', { ref, mobile }),
}

export type Complaint = {
  ref: string; category: ComplaintCategory; village: string; status: ComplaintStatus; priority: SlaLevel
  assigned_to: string | null; created_at: string; updated_at: string; site_name: string | null
  incident_ref: string | null; photos: number; name: string; mobile_masked: string
}
export type ComplaintDetail = Omit<Complaint, 'mobile_masked' | 'photos'> & {
  mobile: string | null; description: string; latitude: number | null; longitude: number | null; language: 'en' | 'te'
  site_code: string | null; resolution_note: string | null; resolved_at: string | null
  photos: { id: string; created_at: string; size_bytes: number }[]
  events: { at: string; actor: string; action: string; from_status: string | null; to_status: string | null; note: string | null; public: boolean }[]
}
export const complaints = {
  list: (f: { status?: string; mine?: boolean } = {}) => get<Complaint[]>(`/api/v1/complaints${qs({ status: f.status, mine: f.mine ? 'true' : undefined })}`),
  get: (ref: string) => get<ComplaintDetail>(`/api/v1/complaints/${enc(ref)}`),
  triage: (ref: string, body: { assigned_to: string; priority?: SlaLevel; site_code?: string; note?: string }) =>
    send<ComplaintDetail>('POST', `/api/v1/complaints/${enc(ref)}/triage`, body),
  progress: (ref: string, note?: string) => send<ComplaintDetail>('POST', `/api/v1/complaints/${enc(ref)}/progress`, { note }),
  note: (ref: string, text: string, isPublic: boolean) => send<ComplaintDetail>('POST', `/api/v1/complaints/${enc(ref)}/notes`, { text, public: isPublic }),
  resolve: (ref: string, note: string) => send<ComplaintDetail>('POST', `/api/v1/complaints/${enc(ref)}/resolve`, { note }),
  reject: (ref: string, note: string) => send<ComplaintDetail>('POST', `/api/v1/complaints/${enc(ref)}/reject`, { note }),
  openIncident: (ref: string) => send<ComplaintDetail>('POST', `/api/v1/complaints/${enc(ref)}/incident`, {}),
  photoUrl: async (id: string) => URL.createObjectURL(await (await check(await fetch(`/api/v1/complaints/photos/${enc(id)}`, { headers: authHeaders() }))).blob()),
}

// ---------------------------------------------------------------- SLA and escalation
export type SlaLevel = 'low' | 'medium' | 'high' | 'critical'
export type SlaKind = 'incident' | 'work_order' | 'maintenance' | 'complaint'
export type SlaStatus = 'on_track' | 'due_soon' | 'overdue' | 'breached'
export type SlaItem = {
  kind: SlaKind; item_id: string; ref: string; title: string; level: SlaLevel; assigned_to: string | null
  site_name: string | null; started_at: string; resolution_due: string; response_due: string | null
  status: SlaStatus; deadline_kind: 'response' | 'resolution'; deadline_at: string; escalation_level: number | null
}
export type SlaPolicy = {
  kind: SlaKind; level: SlaLevel; response_minutes: number | null; resolution_minutes: number; warn_minutes: number
  escalate_after_minutes: number; escalate_admin_after_minutes: number; updated_by: string | null; updated_at: string
}
export type SlaKindStats = { met: number; late: number; open_late: number; open: number; compliance_pct: number | null }
export type SlaSummary = { days: number; counts: Record<SlaStatus, number>; by_kind: Record<SlaKind, SlaKindStats>; compliance_pct: number | null }
export type SlaEscalation = {
  id: number; item_kind: SlaKind; item_ref: string; title: string; level: number; reason: 'response' | 'resolution' | 'manual'
  notified: string[]; created_at: string; site_name: string | null
  level_name: string | null; escalated_by: string | null; owner: string | null; note: string | null
}
export const sla = {
  items: (f: { kind?: SlaKind; status?: SlaStatus; assigned_to?: string } = {}) => get<SlaItem[]>(`/api/v1/sla/items${qs(f)}`),
  summary: (days: number) => get<SlaSummary>(`/api/v1/sla/summary?days=${days}`),
  escalations: () => get<SlaEscalation[]>('/api/v1/sla/escalations'),
  policies: () => get<SlaPolicy[]>('/api/v1/sla/policies'),
  setPolicy: (p: SlaPolicy) => send<SlaPolicy>('PUT', `/api/v1/sla/policies/${p.kind}/${p.level}`, {
    response_minutes: p.response_minutes, resolution_minutes: p.resolution_minutes, warn_minutes: p.warn_minutes,
    escalate_after_minutes: p.escalate_after_minutes, escalate_admin_after_minutes: p.escalate_admin_after_minutes,
  }),
}

export type EscalationLevel = { level: number; name: string; role: string; fallback_role: string }
export type EscalationRule = {
  severity: SlaLevel; start_level: number; max_level: number; level2_ack_minutes: number; notify_next_level: boolean
  response_minutes: number; resolution_minutes: number
}
export const escalation = {
  settings: () => get<{ levels: EscalationLevel[]; rules: EscalationRule[] }>('/api/v1/sla/escalation-settings'),
  setLevel: (l: EscalationLevel) => send<EscalationLevel>('PUT', `/api/v1/sla/escalation-levels/${l.level}`,
    { name: l.name, role: l.role, fallback_role: l.fallback_role }),
  setRule: (r: EscalationRule) => send<EscalationRule>('PUT', `/api/v1/sla/escalation-rules/${r.severity}`, {
    start_level: r.start_level, max_level: r.max_level, level2_ack_minutes: r.level2_ack_minutes, notify_next_level: r.notify_next_level,
  }),
}

export type EmergencyAction = { action: string; why: string; priority: 'immediate' | 'soon'; equipment_control: boolean }
export type Emergency = {
  severity: IncidentSeverity; ai_enabled: boolean; actions: EmergencyAction[]
  assets: {
    site: string | null; device: string | null; downstream: string[]
    readings: { device: string; tag: string; unit: string | null; value: number | null; ts: string; reliable: boolean }[]
    open_alerts: { severity: string; message: string }[]; other_incidents: { ref: string; title: string }[]
  }
  ai: { summary: string; safety_note: string; actions: EmergencyAction[]; created_at: string } | null
}

// ---------------------------------------------------------------- preventive maintenance
export type MaintenanceOutcome = 'completed' | 'partial' | 'not_possible'
type AssetRef = { site_code: string; site_name: string; device_code: string | null; device_name: string | null; component: string | null }
export type MaintenanceSchedule = AssetRef & {
  id: string; ref: string; title: string; instructions: string | null; interval_days: number; next_due: string
  last_done_on: string | null; assigned_to: string | null; active: boolean
  state: 'overdue' | 'due_soon' | 'scheduled' | 'paused'; priority: SlaLevel
  work_order_ref: string | null; pending_ref: string | null
}
export type MaintenanceHistory = AssetRef & {
  source: 'maintenance' | 'work_order'; ref: string; schedule_ref: string | null; incident_ref: string | null
  title: string; due_on: string | null; performed_on: string; performed_by: string; outcome: MaintenanceOutcome; notes: string | null
  review_status: 'submitted' | 'approved' | 'returned'; reviewed_by: string | null; review_note: string | null
  files: { id: string; filename: string }[]
}
export type MaintenanceNotice = { id: number; kind: string; title: string; created_at: string }
type AssetInput = { site_code?: string; device_code?: string; component?: string; title: string }
export type ScheduleFields = { priority: SlaLevel; title: string; component: string | null; instructions: string | null; interval_days: number; next_due: string; assigned_to: string | null }
type WorkDone = { performed_on: string; outcome: MaintenanceOutcome; notes: string }

export type DeviceAssessment = {
  code: string; name: string; site_name: string; priority: 'high' | 'medium' | 'low' | null; reasons: string[]
  action: string; ai_action: string | null; records: number; last_service: string | null; has_facts: boolean
}
export type MaintenanceIntel = { devices: DeviceAssessment[]; window_days: number; ai: { model: string; created_at: string } | null }

export type ComplianceStatus = 'compliant' | 'non_compliant' | 'needs_verification'
export type ComplianceItem = {
  id: string; requirement: string; standard: string; site: string; status: ComplianceStatus; evidence: string
  risk: 'high' | 'medium' | null; action: string | null; report: string; ai: { risk: string; action: string } | null
}
export type Compliance = { start: string; end: string; items: ComplianceItem[] }
const range = (start?: string, end?: string) => (start && end ? `?start=${start}&end=${end}` : '')
export const compliance = {
  get: (start?: string, end?: string) => get<Compliance>(`/api/v1/reports/compliance${range(start, end)}`),
  advise: (start?: string, end?: string) => send<{ advised: number }>('POST', `/api/v1/reports/compliance${range(start, end)}`, {}),
}

export const maintenance = {
  intelligence: () => get<MaintenanceIntel>('/api/v1/maintenance/intelligence'),
  advise: () => send<{ advised: number }>('POST', '/api/v1/maintenance/intelligence', {}),
  schedules: (f: { device?: string } = {}) => get<MaintenanceSchedule[]>(`/api/v1/maintenance/schedules${qs(f)}`),
  history: (f: { device?: string; review?: string } = {}) => get<MaintenanceHistory[]>(`/api/v1/maintenance/history${qs(f)}`),
  create: (body: ScheduleFields & { site_code?: string; device_code?: string }) => send<MaintenanceSchedule>('POST', '/api/v1/maintenance/schedules', body),
  update: (id: string, body: Partial<ScheduleFields & { active: boolean }>) =>
    send<MaintenanceSchedule>('PATCH', `/api/v1/maintenance/schedules/${enc(id)}`, body),
  complete: (id: string, body: WorkDone & { due_on: string }) =>
    send<MaintenanceSchedule & { record_ref: string }>('POST', `/api/v1/maintenance/schedules/${enc(id)}/complete`, body),
  record: (body: AssetInput & WorkDone) => send<{ ref: string }>('POST', '/api/v1/maintenance/records', body),
  review: (ref: string, approve: boolean, note?: string) =>
    send<{ ref: string }>('POST', `/api/v1/maintenance/records/${enc(ref)}/review`, { approve, note }),
  addFile: async (ref: string, file: File) => {
    await check(await fetch(`/api/v1/maintenance/records/${enc(ref)}/files?filename=${enc(file.name)}`, {
      method: 'POST', headers: authHeaders({ 'Content-Type': file.type || 'application/octet-stream' }), body: file,
    }))
  },
  openFile: (id: string, name: string) => download(`/api/v1/maintenance/files/${enc(id)}`, name),
  notifications: () => get<MaintenanceNotice[]>('/api/v1/maintenance/notifications'),
  markRead: () => send<{ ok: boolean }>('POST', '/api/v1/maintenance/notifications/read', {}),
}

// ---------------------------------------------------------------- login, users and roles

type HrPermission = 'hr.view' | 'hr.manage'
export type Permission =
  | 'source.assess' | 'source.approve' | 'source.rules'| HrPermission | 'incident.create' | 'incident.work' | 'incident.assign' | 'incident.approve' | 'sla.manage'
  | 'incident.escalate' | 'equipment.authorize'
  | 'quality.acknowledge' | 'quality.manage' | 'users.manage' | 'alerts.acknowledge' | 'alerts.manage' | 'assets.manage' | 'location.capture' | 'location.verify'
  | 'workflow.start' | 'workflow.review' | 'workflow.approve' | 'workflow.manage' | 'forms.manage' | 'dpr.send' | 'dpr.approve'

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
  forgotAvailable: () => get<{ email_enabled: boolean }>('/api/v1/auth/forgot'),
  forgot: (login: string) => send<{ message: string }>('POST', '/api/v1/auth/forgot', { login }),
  reset: (token: string, new_password: string) => send<void>('POST', '/api/v1/auth/reset', { token, new_password }),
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

// ---------------------------------------------------------------- operational analytics

export type Figure = { value: number | null; method: string; coverage: number; note: string | null }
export type StationDay = {
  day: string
  energy_kwh: Figure | null
  volume_m3: Figure | null
  kwh_per_m3: Figure
  pumping_hours: number | null
  pumps: { pump: string; hours: number; starts: number }[]
}
export type StationAnalytics = {
  site_code: string
  site_name: string
  energy_source: string | null
  volume_source: string | null
  pumps: string[]
  has_real_data: boolean
  note: string | null
  days: StationDay[]
}
export type BalanceVerdict = 'balanced' | 'difference' | 'gain' | 'meter_anomaly' | 'not_measurable' | 'no_flow' | 'incomplete_boundary'
export type BalanceDay = {
  day: string
  inflow_m3: number | null
  outflow_m3: number | null
  difference_m3: number | null
  difference_pct: number | null
  verdict: BalanceVerdict
  reason: string
  meters_reporting?: number
  meters?: number
  storage: { tanks: number; tanks_read: number; level_change_m: { site: string; change_m: number }[]; m3: number | null } | null
}
export type BalanceBoundary = {
  code: string
  name: string
  from: string
  to: string
  inflow: string
  outflow: string
  storage: string
  note?: string
  verified: boolean
  verified_note: string
  summary: { days: number; days_measured: number; inflow_m3: number | null; difference_m3: number | null; difference_pct: number | null; verdicts: Record<string, number> }
  days: BalanceDay[]
}
export type WaterBalance = { tolerance_pct: number; rules: string[]; boundaries: BalanceBoundary[] }
export type Operations = {
  window: { first_day: string; last_day: string; days: number; data_end: string }
  stations: StationAnalytics[]
  bulk: { site_code: string; site_name: string; site_type: string; method: string; days: { day: string; m3: number | null }[] }[]
  balance: WaterBalance
  reservoirs: { site_code: string; site_name: string; note: string | null; days: { day: string; min: number | null; avg: number | null; max: number | null; readings: number }[] }[]
  rules: { excluded_quality_bits: string; min_coverage: number; pumping_hour_kwh: number }
}

export const analytics = {
  report: (days: number) => download(`/api/v1/analytics/operations.xlsx?days=${days}`, 'WaterGrid360_operations.xlsx'),
  anomalies: () => get<Anomalies>('/api/v1/analytics/anomalies'),
  operations: (days: number) => get<Operations>(`/api/v1/analytics/operations?days=${days}`),
}

// ---------------------------------------------------------------- alerts

export type AlertSeverity = 'info' | 'warning' | 'critical'
export type AlertRow = {
  id: string
  rule_code: string
  rule_name: string
  severity: AlertSeverity
  status: 'active' | 'acknowledged' | 'cleared'
  message: string
  value: number | null
  worst_value: number | null
  started_at: string
  raised_at: string
  cleared_at: string | null
  acknowledged_by: string | null
  acknowledged_at: string | null
  last_evaluated_at: string
  site_code: string | null
  site_name: string | null
  device_code: string | null
  tag_code: string | null
  incident_id: string | null
  incident_ref: string | null
  incident_status: string | null
  incident_level: number | null
  incident_acknowledged_at: string | null
  detail: Record<string, unknown>
  events?: { at: string; actor: string; action: string; note: string | null }[]
}
export type AlertRule = {
  code: string
  name: string
  description: string | null
  kind: 'below' | 'above' | 'state_on' | 'power_no_flow' | 'energy_per_m3'
  quantity: string | null
  site_types: string[] | null
  threshold: number | null
  clear_at: number | null
  hold_minutes: number
  severity: AlertSeverity
  auto_incident: boolean
  assign_to: string | null
  enabled: boolean
  updated_by: string | null
  updated_at: string
  open_alerts: number
}
export type AlertSummary = { rows: { status: string; severity: AlertSeverity; n: number }[]; last_run: string | null }

export const alerts = {
  summary: () => get<AlertSummary>('/api/v1/alerts/summary'),
  list: (status = 'open') => get<AlertRow[]>(`/api/v1/alerts${qs({ status })}`),
  get: (id: string) => get<AlertRow>(`/api/v1/alerts/${enc(id)}`),
  acknowledge: (id: string, note?: string) => send<AlertRow>('POST', `/api/v1/alerts/${enc(id)}/acknowledge`, { note }),
  verdict: (id: string, false_alarm: boolean) => send<AlertRow>('POST', `/api/v1/alerts/${enc(id)}/verdict`, { false_alarm }),
  openIncident: (id: string) => send<AlertRow>('POST', `/api/v1/alerts/${enc(id)}/incident`),
  rules: () => get<AlertRule[]>('/api/v1/alerts/rules'),
  updateRule: (code: string, body: Partial<AlertRule>) => send<AlertRule>('PATCH', `/api/v1/alerts/rules/${enc(code)}`, body),
  evaluate: () => send<{ as_of: string; raised: number; updated: number; cleared: number; incidents: number }>('POST', '/api/v1/alerts/evaluate'),
}

// ---------------------------------------------------------------- GIS map

export type RiskType = 'water_shortage' | 'water_quality' | 'service_interruption' | 'infrastructure' | 'sensor_data'
export type MapRisk = {
  site_code: string; type: RiskType; status: 'confirmed' | 'unconfirmed' | 'sensor'; outdated: boolean
  severity: 'critical' | 'high' | 'medium' | 'low' | null; reason: string; evidence: string[]; updated_at: string | null
}
export type RiskArea = { site_code: string; code: string; name: string | null; villages: string[]; geometry: GeoJSON.Geometry }

export type MapSite = {
  code: string
  name: string
  site_type: string
  status: string
  lat: number | null
  lon: number | null
  location_source: 'surveyed' | 'mirrant' | 'approximate' | null
  location_note: string | null
  location_updated_by: string | null
  location_updated_at: string | null
  verification: LocationStatus
  device_count: number
  last_data_at: string | null
  open_alerts: number
  alert_level: 1 | 2 | 3 | null
  open_incidents: number
}

export const gis = {
  risks: () => get<{ risks: MapRisk[]; areas: RiskArea[] }>('/api/v1/map/risks'),
  sites: () => get<MapSite[]>('/api/v1/map/sites'),
  setLocation: (code: string, body: { lat: number; lon: number; source: 'surveyed' | 'approximate'; note?: string }) =>
    send<MapSite>('PATCH', `/api/v1/sites/${enc(code)}/location`, body),
}

// ---------------------------------------------------------------- AI agents

export type ToolCall = { tool: string; args: Record<string, unknown>; ok: boolean; chars: number; ms: number }
/** Plain-code check of an AI answer: are its figures in the data, and was there enough good data? */
export type AnswerCheck = {
  verdict: 'verified' | 'check' | 'insufficient' | 'no_figures'
  figures: number; found: number; not_found: string[]
  readings: { good: number; bad: number; stale: number }; lowered?: number
}
export type AskAnswer = { run_id: string; answer: string; check?: AnswerCheck; tools: ToolCall[]; model: string; data_as_of: string; verification?: { checked: number; not_found: string[] }; second_model?: SecondCheck | null }
export type SecondCheck = { model: string; verdict: 'agree' | 'disagree' | 'unsure' | 'unavailable'; reason: string }
export type Suggestion = {
  id: string
  status: 'pending' | 'accepted' | 'rejected'
  content: {
    summary: string
    probable_causes: { cause: string; likelihood: 'high' | 'medium' | 'low'; evidence: string[] }[]
    suggested_work_orders: { task: string; why: string }[]
    data_gaps: string[]
    safety_note: string
    check?: AnswerCheck
  }
  decided_by: string | null
  decided_at: string | null
  decision_note: string | null
  created_at: string
  requested_by: string
  model: string
  tool_calls: ToolCall[]
}

export const agents = {
  emergency: (ref: string) => get<Emergency>(`/api/v1/incidents/${enc(ref)}/emergency`),
  emergencyAdvice: (ref: string) => send<unknown>('POST', `/api/v1/incidents/${enc(ref)}/emergency`, {}),
  status: () => get<{ enabled: boolean; model: string }>('/api/v1/agents/status'),
  ask: (question: string, history: { role: 'user' | 'assistant'; text: string }[], language: 'en' | 'te' = 'en') =>
    send<AskAnswer>('POST', '/api/v1/agents/ask', { question, history, language }),
  investigate: (ref: string) => send<{ suggestion_id: string }>('POST', `/api/v1/incidents/${enc(ref)}/investigate`),
  suggestions: (ref: string) => get<Suggestion[]>(`/api/v1/incidents/${enc(ref)}/suggestions`),
  briefing: () => get<Briefing | null>('/api/v1/agents/briefing'),
  newBriefing: () => send<Briefing>('POST', '/api/v1/agents/briefing'),
  distribution: () => get<Distribution>('/api/v1/agents/distribution'),
  newDistributionAdvice: () => send<EnergyAdvice>('POST', '/api/v1/agents/distribution'),
  leakage: () => get<Leakage>('/api/v1/agents/leakage'),
  newLeakageAdvice: () => send<LeakageAdvice>('POST', '/api/v1/agents/leakage'),
  pressure: () => get<Pressure>('/api/v1/agents/pressure'),
  newPressureAdvice: () => send<PressureAdvice>('POST', '/api/v1/agents/pressure'),
  supervisor: () => get<Supervisor>('/api/v1/agents/supervisor'),
  newSupervisorAdvice: () => send<SupervisorAdvice>('POST', '/api/v1/agents/supervisor'),
  memory: () => get<SharedMemory>('/api/v1/agents/memory'),
  energy: () => get<Energy>('/api/v1/agents/energy'),
  newEnergyAdvice: () => send<EnergyAdvice>('POST', '/api/v1/agents/energy'),
  treatment: () => get<Treatment>('/api/v1/agents/treatment'),
  newTreatmentAdvice: () => send<TreatmentAdvice>('POST', '/api/v1/agents/treatment'),
  waterQuality: () => get<WaterQuality>('/api/v1/agents/water-quality'),
  newQualityAdvice: () => send<QualityAdvice>('POST', '/api/v1/agents/water-quality'),
  forecast: () => get<Forecast>('/api/v1/analytics/forecast'),
  accuracy: () => get<Accuracy>('/api/v1/agents/accuracy'),
  shadow: () => get<Shadow>('/api/v1/agents/shadow'),
  replay: (days: number) => get<Replay>(`/api/v1/agents/replay?days=${days}`),
  tanks: () => get<Tanks>('/api/v1/agents/tanks'),
  newTankAdvice: () => send<TankAdvice>('POST', '/api/v1/agents/tanks'),
  dataQuality: () => get<DataQuality>('/api/v1/agents/data-quality'),
  newDataQualityAdvice: () => send<DataQualityAdvice>('POST', '/api/v1/agents/data-quality'),
  triage: () => get<Triage | null>('/api/v1/agents/triage'),
  newTriage: () => send<Triage>('POST', '/api/v1/agents/triage'),
  decide: (id: string, body: { accept: boolean; note?: string; work_orders?: number[] }) =>
    send<{ status: string; work_orders_created: number }>('POST', `/api/v1/suggestions/${enc(id)}/decide`, body),
}

export type Briefing = { run_id: string; english: string; telugu: string; check?: AnswerCheck; data_as_of: string; model: string; created_by: string; created_at?: string }
export type DataTrust = {
  code: string; name: string; state: 'silent' | 'unreliable' | 'doubtful' | 'not_checked' | 'trusted'
  open: number; unassigned: number; completeness: number | null; since: string | null; affects: string[]; detail: string
}
export type DataQualityAdvice = { run_id: string; summary: string; data_as_of: string; actions: { code: string; action: string }[]; model: string; created_by: string }
export type DataQuality = { data_as_of: string; checked_up_to: string | null; devices: DataTrust[]; advice: DataQualityAdvice | null }
export type TriageGroup = {
  title: string; kind: 'sensor_fault' | 'communication' | 'power' | 'real_process' | 'configuration' | 'unknown'
  root_cause: string; confidence: 'high' | 'medium' | 'low'; issues: string[]; evidence: string[]; action: string; water_quality_risk: boolean
  devices?: string[]
}
export type Triage = { run_id: string; summary: string; groups: TriageGroup[]; check?: AnswerCheck; data_as_of: string; model: string; created_by: string; created_at?: string }

// ---------------------------------------------------------------- reports (like Mirrant's Generate / View Generated Reports)

export type AnomalyItem = {
  site: string; site_name: string; device: string; tag: string; name: string; unit: string | null; quantity: string; measure: string
  state: 'usual' | 'high' | 'low' | 'not_enough_days' | 'no_data'
  value: number | null; usual: number | null; limit: number | null; change_pct: number | null; days_used: number
}
export type Anomalies = {
  day: string; base_days: number; min_days: number; sensors: number
  counts: Record<AnomalyItem['state'], number>; unusual: AnomalyItem[]; not_judged: AnomalyItem[]
}

export type ReportKind = 'readings' | 'operations' | 'alerts_incidents'
export type CatalogTag = { site: string | null; site_name: string | null; site_type: string | null; device: string; device_name: string; tag_id: string; tag: string; name: string; unit: string | null; quantity: string }
export type ReportRun = {
  id: string; kind: ReportKind; title: string; params: Record<string, unknown>; status: 'done' | 'failed'; error: string | null
  rows: number | null; file_name: string | null; size_bytes: number | null; created_by: string; created_at: string
}
export type ReportRequest = {
  kind: ReportKind; title?: string; format: 'xlsx' | 'csv'; start?: string; end?: string; tag_ids?: string[]
  interval?: 'raw' | '15min' | 'hour' | 'day'; agg?: 'avg' | 'min' | 'max' | 'last'; include_bad?: boolean; days?: number; sheet?: 'alerts' | 'incidents'
}

export const reports = {
  catalog: () => get<{ tags: CatalogTag[]; range: { first_day: string | null; last_day: string | null } }>('/api/v1/reports/catalog'),
  generate: (body: ReportRequest) => send<ReportRun>('POST', '/api/v1/reports', body),
  history: (mine: boolean) => get<ReportRun[]>(`/api/v1/reports?mine=${mine}`),
  download: (r: ReportRun) => download(`/api/v1/reports/${enc(r.id)}/file`, r.file_name ?? 'report'),
  device: (device: string, q: { hours: number; tags: string[]; interval: string; agg: string; format: string; include_bad: boolean; end?: string | null }) =>
    download(`/api/v1/devices/${enc(device)}/download?hours=${q.hours}&tags=${enc(q.tags.join(','))}&interval=${q.interval}&agg=${q.agg}&format=${q.format}&include_bad=${q.include_bad}${q.end ? `&end=${enc(q.end)}` : ''}`, `${device}.${q.format}`),
}

// ---------------------------------------------------------------- report library (Master Reports Module)

export type LibraryReport = {
  id: string; no: number; category: number; name: string; purpose: string
  period: 'range' | 'day' | 'hourly' | 'monthly'; site_filter: boolean; status: 'ready' | 'partial' | 'needs_data'; needs: string | null
  clock: 'data' | 'now'
}
export type LibraryCategory = { no: number; name: string; count: number; status: 'available' | 'planned'; reports: LibraryReport[] }
export type ReportLibrary = {
  total: number; implemented: number; categories: LibraryCategory[]; formats: string[]
  range: { first_day: string | null; last_day: string | null }
  supply_points: { code: string; name: string; site_type: string }[]
}
export type ReportCol = { key: string; label: string; unit: string | null; num: boolean }
export type ReportCell = string | number | null
export type ReportTable = { title: string; columns: ReportCol[]; rows: Record<string, ReportCell>[]; note: string | null }
export type ReportKpi = { label: string; value: ReportCell; unit: string | null; hint: string | null; tone: 'good' | 'warn' | 'bad' | 'neutral' }
export type ReportChart = {
  type: 'bar' | 'stacked' | 'line' | 'pie'; x: string; series: { key: string; label: string }[]
  rows: Record<string, ReportCell>[]; unit: string | null; title: string | null
}
export type ReportResult = LibraryReport & {
  category_name: string; title: string; scheme: string; period: { start: string; end: string; label: string }
  site: string | null; site_name: string | null; generated_by: string; generated_at: string
  version?: string; banner?: string | null
  sample: boolean; include_sample: boolean; kpis: ReportKpi[]; chart: ReportChart | null; tables: ReportTable[]
  notes: string[]; sources: string[]
}
export type ReportQuery = { start?: string; end?: string; site?: string; include_sample?: boolean }
export type ReportFormat = 'pdf' | 'xlsx' | 'csv'

const reportQs = (q: ReportQuery) =>
  [q.start && `start=${enc(q.start)}`, q.end && `end=${enc(q.end)}`, q.site && `site=${enc(q.site)}`,
    q.include_sample && 'include_sample=true'].filter(Boolean).join('&')

export const reportLibrary = {
  list: () => get<ReportLibrary>('/api/v1/reports/library'),
  preview: (id: string, q: ReportQuery) => get<ReportResult>(`/api/v1/reports/library/${enc(id)}?${reportQs(q)}`),
  download: (id: string, format: ReportFormat, q: ReportQuery) =>
    download(`/api/v1/reports/library/${enc(id)}/download?format=${format}&${reportQs(q)}`, `${id}.${format}`),
  /** Opens the PDF in a new tab, ready for the browser's print dialog. */
  print: async (id: string, q: ReportQuery) => {
    const tab = window.open('', '_blank')  // opened now, while the click still counts, so it is not blocked
    let res: Response
    try {
      res = await check(await fetch(`/api/v1/reports/library/${enc(id)}/download?format=pdf&${reportQs(q)}`, { headers: authHeaders() }))
    } catch (e) {
      tab?.close()
      throw e
    }
    const url = URL.createObjectURL(await res.blob())
        if (tab) tab.location.href = url
    else window.location.assign(url)
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },
}

// ---- meter certificates ------------------------------------------------------
export type MeterCertificate = {
  id: string
  device_id: string
  device_code: string
  serial_number: string
  certificate_number: string
  calibration_date: string
  expiry_date: string
  days_left: number
  filename: string
  size_bytes: number
  uploaded_by: string
  uploaded_at: string
}

export const certificates = {
  list: (code: string) => get<MeterCertificate[]>(`/api/v1/devices/${enc(code)}/certificates`),
  /** The request body is the PDF itself; details go in the query string. */
  upload: async (code: string, file: File, details: Record<'serial_number' | 'certificate_number' | 'calibration_date' | 'expiry_date', string>) => {
    const q = new URLSearchParams({ ...details, filename: file.name })
    const res = await check(await fetch(`/api/v1/devices/${enc(code)}/certificates?${q}`, {
      method: 'POST', headers: authHeaders({ 'Content-Type': 'application/pdf' }), body: file,
    }))
    return (await res.json()) as MeterCertificate
  },
  viewUrl: async (id: string) => {
    const res = await check(await fetch(`/api/v1/certificates/${enc(id)}/file`, { headers: authHeaders() }))
    const url = URL.createObjectURL(await res.blob())
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
    return url
  },
}

export type SupplyPoint = { site: string; name: string; state: 'zero' | 'low' | 'no_data' | 'normal'; day: string; m3: number | null; usual: number | null; change_pct: number | null; days_used: number; note: string | null }
export type Distribution = { data_as_of: string; day: string; points: SupplyPoint[]; advice: EnergyAdvice | null }
export type LeakItem = { code: string; name: string; check: string; state: 'investigate' | 'insufficient' | 'normal'; detail: string }
export type LeakageAdvice = { run_id: string; summary: string; actions: { code: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type Leakage = { data_as_of: string; day: string; items: LeakItem[]; advice: LeakageAdvice | null; findings?: LeakFinding[]; nrw?: { available: boolean; missing: string[] } }
export type LeakFinding = {
  site: string; name: string; issue: string; confidence: 'medium' | 'low' | 'none'; why: string; action: string; villages: string[]
  signals: { kind: string; text: string; device: string; trust: string }[]; causes: { cause: string; seen: boolean; detail: string }[]
  limitations: string[]; incidents: { ref: string; title: string; status: string; confirmed_cause: string | null }[]
}
export type PressureSensor = { id: string; name: string; sensor: string; state: 'low' | 'high' | 'no_data' | 'normal'; bar: number | null; usual: number | null; change_pct: number | null; note: string | null }
export type PressureAdvice = { run_id: string; summary: string; actions: { id: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type Pressure = { data_as_of: string; day: string; sensors: PressureSensor[]; advice: PressureAdvice | null }
export type Shadow = { total: number; agreed: number; disagreed: number; waiting: number; with_outcome: number; cases: { ref: string; incident_status: string; ai: string; decision: 'pending' | 'accepted' | 'rejected'; note: string | null; actual: string | null }[] }
export type SupervisorItem = { id: string; priority: number; area: string; name: string; detail: string }
export type SupervisorAdvice = { run_id: string; summary: string; actions: { title: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type Supervisor = { messages: { from: string; to: string; place: string; text: string }[]; conflicts: { place: string; more: string[]; less: string[]; check_first: string }[]; data_as_of: string; items: SupervisorItem[]; areas: { area: string; failed: boolean; flagged: number; unknown: number; urgent?: number | null }[]; plan: string[]; plan_why?: Record<string, string>; advice: SupervisorAdvice | null }
export type MemoryText = string | { written_by_a_person: string; warning?: string } | null
export type SharedMemory = { incidents: { ref: string; site: string | null; status: string; severity: string; opened: string; title: MemoryText; resolution: MemoryText }[]; agent_notes: { agent: string; at: string; summary: string }[] }
export type EnergyStation = { site: string; name: string; state: 'high' | 'no_data' | 'normal'; day: string | null; kwh_per_m3: number | null; usual: number | null; change_pct: number | null; extra_kwh: number | null; days_used: number; note: string | null }
export type EnergyAdvice = { run_id: string; summary: string; actions: { site: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type Energy = { data_as_of: string; high_pct: number; stations: EnergyStation[]; advice: EnergyAdvice | null }
export type TreatmentCheck = { name: string; state: 'ok' | 'attention' | 'no_data'; text: string }
export type TreatmentAdvice = { run_id: string; summary: string; actions: { name: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type Treatment = { data_as_of: string; checks: TreatmentCheck[]; advice: TreatmentAdvice | null }
export type QualityReading = { site: string; device: string; tag: string; water: 'raw' | 'treated'; unit: string | null; value: number | null; at: string | null; state: 'outside' | 'check_sensor' | 'no_recent_data' | 'ok' | 'raw'; low_limit: number | null; high_limit: number | null; min_24h: number | null; max_24h: number | null }
export type QualityAdvice = { run_id: string; summary: string; actions: { device: string; tag: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type WaterQuality = { data_as_of: string; readings: QualityReading[]; advice: QualityAdvice | null }
export type Tank = { site: string; name: string; tag: string; unit: string | null; level: number | null; at: string | null; state: 'low' | 'overflow' | 'check_sensor' | 'no_recent_data' | 'ok'; low_limit: number; overflow_limit: number | null; change_6h: number | null; hours_to_low: number | null }
export type TankAdvice = { run_id: string; summary: string; actions: { site: string; tag: string; action: string }[]; data_as_of: string; model: string; created_by: string; created_at?: string }
export type Tanks = { data_as_of: string; tanks: Tank[]; advice: TankAdvice | null }

export type Replay = { days: number; from: string; to: string; total: number; rules: { rule: string; severity: string; tags: number; count: number }[]; episodes: { rule: string; severity: string; site: string; tag: string; start: string; end: string | null; worst: number; hours: number }[] }

export type Forecast = {
  for_day: string; first_day: string; last_day: string
  rows: {
    site: string; measure: string; unit: string; last: number | null; coverage: number; known: number; days: number; reason: string | null
    series: { day: string; actual: number | null; predicted: number | null }[]
    forecast: { value: number; method: string; days_used: number; tested: number; low: number | null; high: number | null; error_pct: number | null; mae: number; rmse: number; bias: number } | null
  }[]
}

export type Accuracy = { days: number; agents: { agent: string; runs: number; failed: number; failed_pct: number | null; last: string | null; checked: number; unverified: number; second_checked: number; second_disagreed: number }[]; suggestions: { accepted: number; rejected: number; pending: number; accepted_pct: number | null } }

// ---------------------------------------------------------------- HR: employee master (task 133)
export type EmploymentType = 'permanent' | 'daily_rated' | 'contract'
export type EmployeeStatus = 'active' | 'long_leave' | 'retired' | 'left'
export type Employee = { id: string; employee_code: string; full_name: string; designation: string; qualification: string | null; employment_type: EmploymentType; status: EmployeeStatus; joined_on: string | null }
export type Posting = { id: string; site_code: string; site_name: string; from_date: string; to_date: string | null; fte: number }
export const hr = {
  components: (): Promise<SiteComponent[]> => hrComponents.components(),
  saveComponent: (b: Parameters<typeof hrComponents.saveComponent>[0]): Promise<{ id: string }> => hrComponents.saveComponent(b),
  removeComponent: (id: string): Promise<{ id: string }> => hrComponents.removeComponent(id),
  list: () => get<Employee[]>('/api/v1/hr/employees'),
  create: (body: { employee_code: string; full_name: string; designation: string; qualification?: string; employment_type: EmploymentType; joined_on?: string }) =>
    send<Employee>('POST', '/api/v1/hr/employees', body),
  update: (id: string, body: { status: EmployeeStatus }) => send<Employee>('PATCH', `/api/v1/hr/employees/${id}`, body),
  postings: (id: string) => get<Posting[]>(`/api/v1/hr/employees/${id}/postings`),
  addPosting: (id: string, body: { site_code: string; from_date: string; fte: number }) => send<Posting>('POST', `/api/v1/hr/employees/${id}/postings`, body),
  endPosting: (id: string, to_date: string) => send<Posting>('PATCH', `/api/v1/hr/postings/${id}`, { to_date }),
  sites: () => get<{ code: string; name: string }[]>('/api/v1/sites'),
}

export type SiteComponent = { id: string; category: string | null; site_code: string; site_name: string; component_type: string; skill_level: string | null; village_position: string | null; co_located: boolean; op_status: string }
export const hrComponents = {
  components: () => get<SiteComponent[]>('/api/v1/hr/components'),
  saveComponent: (body: { site_code: string; component_type: string; skill_level: string | null; village_position: string | null; co_located: boolean; op_status: string; category: string | null }) =>
    send<{ id: string }>('PUT', '/api/v1/hr/components', body),
  removeComponent: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/components/${id}`),
}

// ---------------------------------------------------------------- HR: staffing norms (task 143)
export type NewNorm = { component_type: string; category: string; jurisdiction: string; unit: string; per_qty: number; staff: number
  benchmark_staff: number | null; min_mld: number | null; max_mld: number | null; rounding: string; source: string; note: string; effective_from: string }
export type StaffNorm = Omit<NewNorm, 'note'> & { id: string; note: string | null; approval_ref: string | null; approved_by: string | null }
export const norms = {
  list: () => get<StaffNorm[]>('/api/v1/hr/norms'),
  add: (body: NewNorm) => send<{ id: string }>('POST', '/api/v1/hr/norms', body),
  approve: (id: string, approval_ref: string) => send<{ id: string }>('POST', `/api/v1/hr/norms/${id}/approve`, { approval_ref }),
  remove: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/norms/${id}`),
}

// ---------------------------------------------------------------- HR: pump station estimate (task 144)
export type PumpRow = { category: 'jjm' | 'legacy'; count: number; raw: number | null; fte: number | null; benchmark: number | null
  norm: { staff: number; per_qty: number; jurisdiction: string; approved: boolean } | null }
export const pumpEstimate = () => get<{ rows: PumpRow[]; unknown: number }>('/api/v1/hr/pump-estimate')

// ---------------------------------------------------------------- HR: intake/headworks estimate (task 145)
export type Headworks = { id: string; site_name: string; component_type: string; op_status: string; gravity: boolean | null; actual_staff: number | null; override_reason: string | null; co_located: boolean; approved_share: boolean }
export const headworks = {
  estimate: () => get<{ items: Headworks[]; norm: { staff: number; per_qty: number; jurisdiction: string; approved: boolean } | null }>('/api/v1/hr/headworks-estimate'),
  save: (id: string, body: { gravity: boolean | null; actual_staff: number | null; override_reason: string | null }) =>
    send<{ id: string }>('PUT', `/api/v1/hr/components/${id}/headworks`, body),
}

// ---------------------------------------------------------------- HR: RSFP/SSFP/OHT/GSR estimates (tasks 146-149)
export type TypeEstimate = { type: 'rsfp' | 'ssfp' | 'oht' | 'gsr'; unknown: number; shared: number; unapproved: number
  rows: { category: 'jjm' | 'legacy'; count: number; raw: number | null; fte: number | null
    norm: { staff: number; per_qty: number; jurisdiction: string; approved: boolean } | null }[] }
export const typeEstimates = () => get<TypeEstimate[]>('/api/v1/hr/type-estimates')

// ---------------------------------------------------------------- HR: shared crews (task 150)
export type Sharing = { host_id: string | null; sharing_ref: string | null; safety_ok: boolean }
export type SharedItem = Sharing & { id: string; site_name: string; component_type: string }
export const sharedCrews = {
  list: () => get<{ items: SharedItem[]; hosts: { id: string; site_name: string; component_type: string }[] }>('/api/v1/hr/shared-crews'),
  save: (id: string, body: Sharing) => send<{ id: string }>('PUT', `/api/v1/hr/components/${id}/sharing`, body),
}

// ---------------------------------------------------------------- HR: raw and gravity mains (task 151)
export type NewCorridor = { name: string; main_type: string; category: string | null; length_km: number; overlap_km: number
  verified: boolean; difficulty: string; rate_staff: number | null; rate_km: number | null; rate_reason: string | null; shared_with: string | null }
export type MainRow = { main_type: string; category: string; km: number; raw: number; fte: number; missing: number
  norm: { staff: number; per_qty: number; jurisdiction: string; approved: boolean } | null }
export const mains = {
  estimate: () => get<{ items: (NewCorridor & { id: string })[]; rows: MainRow[]; unverified: number; unknown: number }>('/api/v1/hr/main-estimate'),
  add: (body: NewCorridor) => send<{ id: string }>('POST', '/api/v1/hr/main-corridors', body),
  remove: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/main-corridors/${id}`),
}

// ---------------------------------------------------------------- HR: shared assets (task 154)
export type SharedAsset = { kind: string; id: string; name: string; type: string; fte: number | null }
export type NewShare = { kind: string; asset_id: string; scheme: string; share_pct: number; is_host: boolean; rationale: string; duties: string }
export const shares = {
  list: () => get<{ assets: SharedAsset[]; shares: (NewShare & { id: string })[] }>('/api/v1/hr/shared-assets'),
  add: (body: NewShare) => send<{ id: string }>('POST', '/api/v1/hr/asset-shares', body),
  remove: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/asset-shares/${id}`),
}

// ---------------------------------------------------------------- HR: staffing discrepancies (task 155)
export type FigureSaved = { annex_total: number | null; approved_actual: number | null; source: string
  selected: string | null; selected_value: number | null; justification: string | null }
export type FigureRow = { component_type: string; category: string; calculated: number | null; saved: FigureSaved | null }
export const figures = {
  list: () => get<FigureRow[]>('/api/v1/hr/staff-figures'),
  save: (body: Omit<FigureSaved, 'selected_value'> & { component_type: string; category: string }) =>
    send<{ id: string }>('PUT', '/api/v1/hr/staff-figures', body),
}

// ---------------------------------------------------------------- HR: deployment register (task 156)
export type RegisterPerson = { id: string; employee_code: string; full_name: string; employment_type: string
  status: string; skill_level: string | null; retire_on: string | null; on_leave: boolean; past_retirement: boolean
  deployed_fte: number; postings: { id: string; site_name: string; fte: number; shift: string | null }[]
  leaves: { id: string; from_date: string; to_date: string }[] }
export type Register = { people: RegisterPerson[]
  vacancies: { id: string; site_name: string; designation: string; skill_level: string | null; posts: number }[]
  summary: Record<string, number> }
export const register = {
  get: () => get<Register>('/api/v1/hr/deployment'),
  details: (id: string, body: { skill_level: string | null; retire_on: string | null }) =>
    send<{ id: string }>('PUT', `/api/v1/hr/employees/${id}/register`, body),
  addLeave: (id: string, body: { from_date: string; to_date: string }) =>
    send<{ id: string }>('POST', `/api/v1/hr/employees/${id}/leave`, body),
  removeLeave: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/leave/${id}`),
  shift: (id: string, shift: string | null) => send<{ id: string }>('PUT', `/api/v1/hr/postings/${id}/shift`, { shift }),
  addVacancy: (body: { site_code: string; designation: string; skill_level: string | null; posts: number }) =>
    send<{ id: string }>('POST', '/api/v1/hr/vacancies', body),
  removeVacancy: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/vacancies/${id}`),
}

// ---------------------------------------------------------------- HR: staffing gap (task 157)
export type GapRow = { id: string; division: string; required: number; available: number; source: string
  deficit: number; surplus: number }
export type StaffGapData = { rows: GapRow[]
  totals: { required: number; available: number; deficit: number; surplus: number; net: number }
  live: { required: number; available: number } }
export const staffGap = {
  get: () => get<StaffGapData>('/api/v1/hr/staff-gap'),
  save: (body: { division: string; required: number; available: number; source: string }) =>
    send<{ id: string }>('PUT', '/api/v1/hr/staff-gap', body),
  remove: (id: string) => send<{ id: string }>('DELETE', `/api/v1/hr/staff-gap/${id}`),
}
// ---- source risk assessment ------------------------------------------------------------------------

export type RiskLevel = 'high' | 'medium' | 'low' | 'insufficient'
export type RiskRule = { level: 'high' | 'medium' | 'low'; factor: string; op: string; value: number | string }
export type SourceRow = {
  id: string; name: string; source_type: string; location: string; priority: string | null; priority_ref: string | null
  risk_level: RiskLevel; reasons: string[]; assessed_on: string | null; status: string; verified_inspections: number; shortages: number; next_action: string | null
}
export type SourceDetail = Pick<SourceRow, 'id' | 'name' | 'source_type' | 'location' | 'priority' | 'priority_ref'> & {
  inspections: { id: string; inspected_on: string; inspector: string; condition: string; observations: string; filename: string; status: string; recorded_by: string }[]
  shortage_records: { id: string; started_on: string; ended_on: string | null; details: string; reference: string }[]
  assessments: {
    id: string; assessed_on: string; risk_level: RiskLevel; reasons: string[]; status: string; assessed_by: string; decided_by: string | null; decision_note: string | null
    factors: Record<string, number | string | null>
    evidence: { rule_set: string | null; inspection: string | null; shortages: string[]; availability_reference: string | null }
  }[]
}
export type RuleSet = {
  id: string; title: string; approval_reference: string; inspection_valid_days: number; shortage_lookback_years: number
  rules: RiskRule[]; status: string; created_by: string; approved_by: string | null
}
export type SourceOptions = { schemes: { id: string; name: string }[]; sites: { id: string; name: string; scheme_id: string }[]; factors: Record<string, string>; conditions: string[] }

const SRC = '/api/v1/sources'
export const sourceRisk = {
  list: () => get<SourceRow[]>(SRC),
  options: () => get<SourceOptions>(`${SRC}/options`),
  detail: (id: string) => get<SourceDetail>(`${SRC}/${id}`),
  rules: () => get<RuleSet[]>(`${SRC}/rules`),
  post: (path: string, body?: unknown) => send<unknown>('POST', `${SRC}${path}`, body),
  setPriority: (id: string, body: unknown) => send<unknown>('PATCH', `${SRC}/${id}/priority`, body),
  inspect: async (id: string, fields: Record<string, string>, file: File) => {
    await check(await fetch(`${SRC}/${id}/inspections${qs({ ...fields, filename: file.name })}`, {
      method: 'POST', headers: authHeaders({ 'Content-Type': file.type }), body: file,
    }))
  },
  file: (inspectionId: string, name: string) => download(`${SRC}/inspections/${inspectionId}/file`, name),
}

// ---------------------------------------------------------------- location verification (task 061)

export type LocationStatus = 'not_verified' | 'pending' | 'verified' | 'rejected'

export type LocationCapture = {
  client_id: string
  lat: number
  lon: number
  accuracy_m: number
  captured_at: string
  note: string | null
  photos: string[] // base64 JPEG
}

export type LocationRecord = Omit<LocationCapture, 'photos'> & {
  id: string
  site_code: string
  status: Exclude<LocationStatus, 'not_verified'>
  received_at: string
  submitted_by: string
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
  replaced_lat: number | null
  replaced_lon: number | null
  replaced_source: string | null
  photo_ids: string[]
}

export type LocationOverview = {
  code: string
  name: string
  lat: number | null
  lon: number | null
  location_source: MapSite['location_source']
  status: LocationStatus
  history: LocationRecord[]
}

export const location = {
  overview: (code: string) => get<LocationOverview>(`/api/v1/sites/${enc(code)}/location-verifications`),
  submit: (code: string, body: LocationCapture) => send<LocationRecord>('POST', `/api/v1/sites/${enc(code)}/location-verifications`, body),
  review: (id: string, decision: 'approve' | 'reject', note: string | null) =>
    send<LocationRecord>('POST', `/api/v1/location-verifications/${enc(id)}/review`, { decision, note }),
  photo: async (id: string) => (await check(await fetch(`/api/v1/location-photos/${enc(id)}`, { headers: authHeaders() }))).blob(),
}

// ---------------------------------------------------------------- device asset verification (Task 066)

export type DeviceVerification = {
  id: string; serial_number: string | null; asset_condition: AssetCondition; operational_status: OperationalStatus
  note: string | null; status: 'pending' | 'verified' | 'rejected'; submitted_by: string; submitted_at: string
  reviewed_by: string | null; reviewed_at: string | null; review_note: string | null; corrections: string | null
  photo_ids: string[]
}
export type AssetCondition = 'good' | 'fair' | 'poor' | 'damaged'
export type OperationalStatus = 'working' | 'partly_working' | 'not_working'
export type DeviceVerificationOverview = {
  asset: {
    code: string; vendor_device_id: string | null; name: string; vendor_device_type: string | null; site_name: string
    serial_number: string | null; asset_condition: AssetCondition | null; operational_status: OperationalStatus | null
    verified_by: string | null; verified_at: string | null
  }
  status: LocationStatus
  history: DeviceVerification[]
}

export const deviceVerification = {
  overview: (code: string) => get<DeviceVerificationOverview>(`/api/v1/devices/${enc(code)}/verifications`),
  submit: (code: string, body: { serial_number: string | null; asset_condition: AssetCondition; operational_status: OperationalStatus; note: string | null; photos: string[] }) =>
    send<DeviceVerificationOverview>('POST', `/api/v1/devices/${enc(code)}/verifications`, body),
  review: (id: string, decision: 'approve' | 'reject', reason: string | null, corrections: string | null) =>
    send<{ ok: boolean }>('POST', `/api/v1/device-verifications/${enc(id)}/review`, { decision, reason, corrections }),
  photo: async (id: string) => (await check(await fetch(`/api/v1/device-verification-photos/${enc(id)}`, { headers: authHeaders() }))).blob(),
}

// ---------------------------------------------------------------- verification progress (Task 067)

export type AssetProgress = {
  total: number; new: number; verified: number; pending: number; rejected: number; untagged: number; percent: number | null
}
export type VerificationProgressData = {
  cutoff: string
  sites: AssetProgress
  devices: AssetProgress
  pipelines: { total_km: number; verified_km: number; pending_km: number; rejected_km: number; reliable: boolean; percent: number | null }
}
export const verificationProgress = (cutoff: string) =>
  get<VerificationProgressData>(`/api/v1/map/verification-progress${cutoff ? `?cutoff=${cutoff}` : ''}`)

// ---------------------------------------------------------------- shared platform (workflow, forms, master data, lineage, documents)
async function sendFile<T>(path: string, file: Blob, type: string): Promise<T> {
  const res = await check(await fetch(path, { method: 'POST', headers: authHeaders({ 'Content-Type': type }), body: file }))
  return (await res.json()) as T
}

export type FlowMove = { action: string; label: string; note_required: boolean; blocked: string | null }
export type FlowItem = {
  id: string; ref: string; title: string; entity_type: string; entity_id: string | null; state: string; state_label: string; final: boolean; overdue: boolean
  template_name: string; template_code: string; template_version: number; assigned_to: string | null; created_by: string; submitted_by: string
  due_at: string | null; escalated_at: string | null; created_at: string; updated_at: string; moves: FlowMove[]
  dpr?: { purpose: string; estimated_cost: number | null; filename: string; size_bytes: number; site_name: string | null } | null
  events?: { at: string; actor: string; action: string; to_label: string; note: string | null }[]
}
export type FlowDefinition = {
  states: { code: string; label: string; final?: boolean; sla_hours?: number }[]
  transitions: { action: string; label: string; from: string[]; to: string; permission: string; second_person?: boolean; note_required?: boolean; submits?: boolean }[]
}
export type FlowTemplate = { id: string; code: string; version: number; name: string; entity_type: string; status: 'draft' | 'active' | 'retired'
  created_by: string; activated_by: string | null; definition: FlowDefinition }
export const workflow = {
  items: (openOnly: boolean) => get<FlowItem[]>(`/api/v1/workflow/items?open_only=${openOnly}`),
  item: (ref: string) => get<FlowItem>(`/api/v1/workflow/items/${enc(ref)}`),
  start: (body: { template_code: string; title: string; entity_id: string | null }) => send<FlowItem>('POST', '/api/v1/workflow/items', body),
  /** An engineer's DPR; the request body is the PDF. */
  sendDpr: (file: File, d: { title: string; purpose: string; cost?: string; site_code?: string }) =>
    sendFile<FlowItem>(`/api/v1/dprs${qs({ ...d, filename: file.name })}`, file, file.type || 'application/pdf'),
  move: (ref: string, action: string, note?: string) => send<FlowItem>('POST', `/api/v1/workflow/items/${enc(ref)}/move`, { action, note }),
  assign: (ref: string, assigned_to: string) => send<FlowItem>('POST', `/api/v1/workflow/items/${enc(ref)}/assign`, { assigned_to }),
  templates: () => get<FlowTemplate[]>('/api/v1/workflow/templates'),
  addTemplate: (body: { code: string; name: string; entity_type: string; definition: unknown }) => send<FlowTemplate>('POST', '/api/v1/workflow/templates', body),
  activate: (id: string) => send<FlowTemplate>('POST', `/api/v1/workflow/templates/${id}/activate`),
}

export type FormField = { code: string; label: string; type: 'text' | 'number' | 'date' | 'yes_no' | 'choice' | 'photo'; required?: boolean; options?: string[]; min?: number; max?: number }
export type FormTemplate = { id: string; code: string; version: number; name: string; asset: 'none' | 'site' | 'device'; gps_required: boolean; fields: FormField[]
  status: 'draft' | 'published' | 'retired'; created_by: string; published_by: string | null }
export type FormRow = { id: string; ref: string; form_name: string; version: number; site_name: string | null; device_name: string | null; created_by: string
  created_at: string; captured_at: string; latitude: number | null; longitude: number | null; accuracy_m: number | null; workflow_ref: string; state: string }
export type FormDetail = FormRow & { answers: Record<string, string | number | boolean>; fields: FormField[]; files: { id: string; field: string; filename: string }[] }
export type NewSubmission = { client_id: string; template_id: string; answers: Record<string, string | number | boolean>; site_code: string | null; device_code: string | null
  latitude: number | null; longitude: number | null; accuracy_m: number | null; captured_at: string; photos: { field: string; filename: string; content_type: string; data: string }[] }
export const forms = {
  templates: () => get<FormTemplate[]>('/api/v1/forms'),
  add: (body: Pick<FormTemplate, 'code' | 'name' | 'asset' | 'gps_required' | 'fields'>) => send<FormTemplate>('POST', '/api/v1/forms', body),
  publish: (id: string) => send<FormTemplate>('POST', `/api/v1/forms/${id}/publish`),
  submissions: () => get<FormRow[]>('/api/v1/form-submissions'),
  submission: (ref: string) => get<FormDetail>(`/api/v1/form-submissions/${enc(ref)}`),
  submit: (body: NewSubmission) => send<FormDetail>('POST', '/api/v1/form-submissions', body),
}

export type Area = { id: string; level: string; code: string; name: string; name_te: string | null; lgd_code: string | null; parent_code: string | null; parent_name: string | null; sites: number }
export type AreaLoad = { rows: number; new: number; updated: number; problem_count: number; problems: { row: number; code: string | null; problem: string }[]; saved: boolean }
export const master = {
  areas: () => get<{ areas: Area[]; sites: { code: string; name: string; site_type: string; area_code: string | null; area_name: string | null }[]; without_lgd: number }>('/api/v1/master/areas'),
  save: (body: Pick<Area, 'level' | 'code' | 'name' | 'name_te' | 'lgd_code' | 'parent_code'>) => send<AreaLoad>('PUT', '/api/v1/master/areas', body),
  load: (file: File, dryRun: boolean) => sendFile<AreaLoad>(`/api/v1/master/areas/import?dry_run=${dryRun}`, file, 'text/csv'),
  siteArea: (site: string, area_code: string | null) => send<{ ok: boolean }>('PUT', `/api/v1/master/sites/${enc(site)}/area`, { area_code }),
}

export type LineageTag = { device: string; device_name: string; site: string; site_name: string; tag: string; tag_name: string; unit: string | null; method: string[]; files: { file: string; sha256: string; source: string }[] }
export type ReportLineage = { tags: LineageTag[]; all_readings: boolean; from: string; to: string; rules: Record<string, number> }
export type TagLineage = {
  tag: { code: string; name: string; unit: string | null; kind: string; device_name: string; site_name: string }
  summary: { n: number; used: number; total: number | null; mean: number | null; low: number | null; high: number | null }
  files: { id: string; file_name: string; file_sha256: string; rows_read: number; rows_loaded: number; rows_bad: number; source: string }[]
  rejected_rows: number; cut: boolean; rows: { ts: string; value: number; flags: string[] }[]
}
export type ReadingLineage = { ts: string; value: number; unit: string | null; flags: string[]
  files: { file_name: string; file_sha256: string; source_row: { found: boolean; row?: number; text?: string; why?: string } }[]
  correction: { raw: string; reason_code: string; resolved_by: string; note: string | null } | null }
export type Snapshot = { ref: string; report_id: string; title: string; sha256: string; created_by: string; created_at: string; workflow_ref: string; state: string }
export const lineage = {
  report: (id: string, q: ReportQuery) => get<ReportLineage>(`/api/v1/lineage/report/${enc(id)}?${reportQs(q)}`),
  tag: (device: string, tag: string, start: string, end: string) => get<TagLineage>(`/api/v1/lineage/tag/${enc(device)}/${enc(tag)}?start=${start}&end=${end}`),
  reading: (device: string, tag: string, at: string) => get<ReadingLineage>(`/api/v1/lineage/reading/${enc(device)}/${enc(tag)}?at=${enc(at)}`),
  snapshots: () => get<Snapshot[]>('/api/v1/report-snapshots'),
  snapshot: (ref: string) => get<Snapshot & { intact: boolean; result: ReportResult; lineage: ReportLineage }>(`/api/v1/report-snapshots/${enc(ref)}`),
  freeze: (report_id: string, q: ReportQuery) => send<Snapshot>('POST', '/api/v1/report-snapshots', { report_id, ...q }),
}

export type ReconRun = { id: number; at: string; source: string; files: number; rows_checked: number; mismatches: number; passed: boolean; created_by: string | null }
export type MatchRow = { row: number; device: string; tag: string; day?: string; value?: number; ours?: number; gap?: number; problem?: string }
export type ReconDetail = ReconRun & { detail: { missing_files?: number; problems?: { file: string; check: string; problem: string }[]
  counts?: Record<'rows' | 'matched' | 'different' | 'not_with_us' | 'unreadable', number>; different?: MatchRow[]; not_with_us?: MatchRow[]; unreadable?: MatchRow[] } }
export type ReconBalance = Record<'files' | 'loaded_files' | 'skipped_files' | 'failed_files' | 'rows_read' | 'rows_bad' | 'rows_duplicate' | 'rows_conflict' | 'not_counted'
  | 'rows_stored' | 'quarantined' | 'quarantine_differs', number>
export const recon = {
  overview: () => get<{ balance: ReconBalance; runs: ReconRun[]; files_here: boolean }>('/api/v1/reconciliation'),
  run: (id: number) => get<ReconDetail>(`/api/v1/reconciliation/${id}`),
  start: () => send<{ started: boolean }>('POST', '/api/v1/reconciliation/run'),
  match: (file: File, source: string, tolerance: number) => sendFile<{ id: number }>(`/api/v1/reconciliation/match?source=${enc(source)}&tolerance_pct=${tolerance}`, file, 'text/csv'),
  runQuality: () => send<{ started: boolean }>('POST', '/api/v1/quality/run'),
}

export type EvidenceRow = { area: 'incident' | 'maintenance' | 'form' | 'document' | 'dpr'; id: string; ref: string; title: string; filename: string; content_type: string
  size_bytes: number; sha256: string; scan_status: 'basic' | 'clean' | null; actor: string; at: string; description: string | null }
const FILE_PATH = { incident: (id: string) => `evidence/${id}/file`, maintenance: (id: string) => `maintenance/files/${id}`, form: (id: string) => `form-files/${id}`,
  document: (id: string) => `documents/${id}/file`, dpr: (id: string) => `dprs/${id}/file` }
export const evidenceFiles = {
  list: (q: string) => get<EvidenceRow[]>(`/api/v1/evidence?q=${enc(q)}`),
  open: (area: EvidenceRow['area'], id: string, name: string) => download(`/api/v1/${FILE_PATH[area](enc(id))}`, name),
}

export type DocRow = { id: string; ref: string; kind: string; title: string; filename: string; page_count: number; created_by: string; created_at: string; workflow_ref: string; state: string; finished_at: string | null }
export type DocField = { id: string; name: string; value: string; page: number; quote: string; quote_found: boolean | null; source: 'ai' | 'person'
  status: 'proposed' | 'confirmed' | 'corrected' | 'rejected'; final_value: string | null; decided_by: string | null }
export type DocDetail = DocRow & { pages: string[]; names: string[]; fields: DocField[] }
export const documents = {
  list: () => get<DocRow[]>('/api/v1/documents'),
  one: (ref: string) => get<DocDetail>(`/api/v1/documents/${enc(ref)}`),
  add: (file: File, kind: string, title: string) => sendFile<DocDetail>(`/api/v1/documents?kind=${kind}&title=${enc(title)}&filename=${enc(file.name)}`, file, 'application/pdf'),
  extract: (ref: string) => send<DocDetail>('POST', `/api/v1/documents/${enc(ref)}/extract`),
  addField: (ref: string, body: { name: string; value: string; page: number; quote: string }) => send<DocDetail>('POST', `/api/v1/documents/${enc(ref)}/fields`, body),
  decide: (ref: string, field: string, status: string, final_value?: string) => send<DocDetail>('POST', `/api/v1/documents/${enc(ref)}/fields/${field}`, { status, final_value }),
}
