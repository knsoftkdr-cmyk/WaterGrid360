import { FlaskConical } from 'lucide-react'
import { agents } from '../api'
import { useLoad } from '../hooks'
import { tr } from '../i18n'
import { Card, Notice } from './ui'

/** AI shadow mode: the AI suggestion beside the engineer's decision and the actual resolution. */
export function ShadowCard() {
  const { data, error } = useLoad(agents.shadow)
  return (
    <Card className="mt-6" title={<><FlaskConical size={14} /> {tr('AI shadow-mode testing')}</>}>
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <p className="text-[12.5px] text-slate-500">Loading…</p>}
      {data && (
        <>
          <p className="mb-2 text-[13px] text-ink">
            {data.total} suggestions: {data.agreed} accepted, {data.disagreed} rejected, {data.waiting} waiting · {data.with_outcome} have an actual resolution
          </p>
          <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto text-[12.5px]">
            {data.cases.map((c, n) => (
              <li key={n} className="py-2">
                <b className="font-semibold text-ink">{c.ref}</b> <span className="text-slate-400">({c.incident_status.replace('_', ' ')})</span>
                <p className="text-slate-600">AI said: {c.ai}</p>
                <p className="text-slate-600">Engineer: {c.decision === 'pending' ? 'not decided' : c.decision}{c.note ? ` (${c.note})` : ''}</p>
                <p className="text-slate-600">Actually done: {c.actual ?? 'not written yet'}</p>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-slate-400">The AI suggestion operates nothing. An accepted suggestion may have shaped the work done; the engineer judges whether it was right.</p>
        </>
      )}
    </Card>
  )
}
