import type { IncidentSeverity, IncidentStatus } from '../api'

export const STATUS_LABEL: Record<IncidentStatus, string> = {
  open: 'Open',
  assigned: 'Assigned',
  in_progress: 'In progress',
  pending_approval: 'Awaiting approval',
  closed: 'Closed',
}
export const STATUS_ORDER: IncidentStatus[] = ['open', 'assigned', 'in_progress', 'pending_approval', 'closed']

const STATUS_STYLE: Record<IncidentStatus, string> = {
  open: 'bg-red-50 text-red-700 ring-red-200',
  assigned: 'bg-amber-50 text-amber-700 ring-amber-200',
  in_progress: 'bg-sky-50 text-sky-700 ring-sky-200',
  pending_approval: 'bg-violet-50 text-violet-700 ring-violet-200',
  closed: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
}
const SEV_STYLE: Record<IncidentSeverity, string> = {
  critical: 'bg-red-600 text-white',
  high: 'bg-orange-500 text-white',
  medium: 'bg-amber-100 text-amber-800',
  low: 'bg-slate-100 text-slate-600',
}

export const CATEGORY_LABEL: Record<string, string> = {
  data_quality: 'Data quality',
  equipment: 'Equipment',
  water_quality: 'Water quality',
  supply: 'Supply',
  energy: 'Energy',
  other: 'Other',
}

export function StatusPill({ status }: { status: IncidentStatus }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${STATUS_STYLE[status]}`}>
      <span className={`h-1.5 w-1.5 rounded-full bg-current ${status === 'open' || status === 'pending_approval' ? 'animate-pulse' : ''}`} />
      {STATUS_LABEL[status]}
    </span>
  )
}

export function SeverityPill({ severity }: { severity: IncidentSeverity }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${SEV_STYLE[severity]}`}>{severity}</span>
}

/** Workflow stepper: Open → Assigned → In progress → Awaiting approval → Closed. */
export function Stepper({ status }: { status: IncidentStatus }) {
  const at = status === 'closed' ? STATUS_ORDER.length : STATUS_ORDER.indexOf(status)
  return (
    <ol className="flex items-center">
      {STATUS_ORDER.map((s, i) => (
        <li key={s} className="flex flex-1 items-center last:flex-none">
          <div className="flex flex-col items-center gap-1.5">
            <span className={`flex h-8 w-8 items-center justify-center rounded-full text-[12px] font-bold transition-all duration-500 ${
              i < at ? 'bg-water-600 text-white' : i === at ? 'bg-water-400 text-navy ring-4 ring-water-200 scale-110' : 'bg-slate-100 text-slate-400'}`}>
              {i < at ? '✓' : i + 1}
            </span>
            <span className={`whitespace-nowrap text-[11px] ${i === at ? 'font-semibold text-ink' : 'text-slate-400'}`}>{STATUS_LABEL[s]}</span>
          </div>
          {i < STATUS_ORDER.length - 1 && (
            <div className="mx-2 mb-5 h-1 flex-1 overflow-hidden rounded-full bg-slate-100">
              <div className="h-full rounded-full bg-water-600 transition-[width] duration-700" style={{ width: i < at ? '100%' : '0%' }} />
            </div>
          )}
        </li>
      ))}
    </ol>
  )
}

export const field = 'mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-ink outline-none transition focus:border-water-500 focus:ring-2 focus:ring-water-200'

/** Age against the wall clock: incidents happen now, unlike readings replayed from the export. */
export function ago(ts: string): string {
  const s = Math.max(0, (Date.now() - new Date(ts).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}
