/** Failed results, retests and closure checks of a water quality incident. */
import { Link } from 'react-router-dom'
import type { Incident } from '../api'
import { useAuth } from '../auth'
import { formatIST } from '../hooks'
import { Badge, Card } from './ui'

type Result = { source: 'laboratory' | 'field'; sample_id: string; sample_code: string; parameter: string; name: string; value: number; unit: string; limit: string; kind: 'original' | 'repeat' | 'retest'; passed: boolean; collected_at: string; approved_by: string }
type WaterQuality = { site: string; water_type: string; eligible: boolean; checks: { label: string; done: boolean }[]; results: Result[] }

export const waterQualityOf = (i: Incident) => (i as Incident & { water_quality?: WaterQuality | null }).water_quality ?? null

export function WaterQualityCard({ incident }: { incident: Incident }) {
  const { can } = useAuth()
  const w = waterQualityOf(incident)
  if (!w) return null
  const retest = (tab: string) => `/wtp?tab=${tab}&site=${encodeURIComponent(w.site)}&water=${w.water_type}`
  const button = 'inline-flex min-h-10 items-center rounded-lg border border-slate-200 bg-white px-4 text-sm font-medium text-slate-700'
  const rows = (title: string, list: Result[]) => (
    <div>
      <p className="font-medium text-ink">{title}</p>
      {!list.length && <p className="text-slate-500">None yet. An approved result appears here automatically.</p>}
      {list.map((r) => (
        <p key={`${r.sample_id}-${r.parameter}`} className="flex flex-wrap items-center gap-2 border-b border-slate-100 py-1">
          <Link className="underline" to={`/wtp?tab=${r.source === 'field' ? 'field' : 'lab'}`}>{r.sample_code}</Link>
          <span className="flex-1">{r.name}: <b>{r.value} {r.unit}</b> · limit {r.limit} · collected {formatIST(r.collected_at)} · approved by {r.approved_by}</span>
          <Badge status={r.passed ? 'ok' : 'breached'} label={r.passed ? 'Pass' : 'Fail'} />
        </p>
      ))}
    </div>
  )
  return (
    <Card title="Water quality non-conformance">
      <div className="space-y-3 text-sm text-slate-700">
        {rows('Original failed results', w.results.filter((r) => r.kind === 'original'))}
        {rows('Later results', w.results.filter((r) => r.kind !== 'original'))}
        <div>
          <p className="font-medium text-ink">Before this can be closed</p>
          {w.checks.map((c) => <p key={c.label} className={c.done ? 'text-emerald-700' : 'text-amber-700'}>{c.done ? '✓' : '○'} {c.label}</p>)}
          <p className="text-slate-500">Record corrective actions under Work orders, then an authorized officer approves closure.</p>
        </div>
        {incident.status !== 'closed' && (
          <div className="flex flex-wrap gap-2">
            {can('lab.collect') && <Link className={button} to={retest('lab')}>Retest in laboratory</Link>}
            {can('ftk.test') && <Link className={button} to={retest('field')}>Retest with field kit</Link>}
          </div>
        )}
      </div>
    </Card>
  )
}
