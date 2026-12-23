import { Gauge } from 'lucide-react'
import { agents } from '../api'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'
import { Card, Notice } from './ui'

/** AI accuracy monitoring: runs, failures and engineers' decisions over the last 30 days. */
export function AccuracyCard() {
  const { data, error } = useLoad(agents.accuracy)
  return (
    <Card className="mt-6" title={<><Gauge size={14} /> {tr('AI accuracy monitoring')}</>}>
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <p className="text-[12.5px] text-slate-500">Loading…</p>}
      {data && (
        <>
          <p className="mb-2 text-[13px] text-ink">
            Suggestions in the last {data.days} days: {data.suggestions.accepted} accepted, {data.suggestions.rejected} rejected, {data.suggestions.pending} waiting
            {data.suggestions.accepted_pct === null ? ' · nothing decided yet' : ` · ${data.suggestions.accepted_pct}% accepted`}
          </p>
          <ul className="divide-y divide-slate-100 text-[12.5px]">
            {data.agents.map((a) => (
              <li key={a.agent} className="flex flex-wrap gap-x-3 py-1.5">
                <b className="font-semibold text-ink">{a.agent}</b>
                <span className="ml-auto text-ink">{a.runs} runs</span>
                <span className={a.failed ? 'text-red-700' : 'text-slate-500'}>{a.failed} failed ({a.failed_pct ?? 0}%)</span>
                {a.checked > 0 && <span className={a.unverified ? 'text-amber-700' : 'text-emerald-700'}>{a.unverified} of {a.checked} checked had numbers not in the data</span>}
                {a.second_checked > 0 && <span className={a.second_disagreed ? 'text-amber-700' : 'text-emerald-700'}>second model disagreed on {a.second_disagreed} of {a.second_checked}</span>}
                <span className="text-slate-500">last {formatIST(a.last)}</span>
              </li>
            ))}
          </ul>
          {!data.agents.length && <p className="text-[12.5px] text-slate-500">No AI runs in this period.</p>}
          <p className="mt-2 text-[11px] text-slate-400">Shows failures and what engineers accepted. It does not prove an answer was right.</p>
        </>
      )}
    </Card>
  )
}
