/** Correlated pressure and flow findings inside the Leakage intelligence card. */
import { Link } from 'react-router-dom'
import type { LeakFinding } from '../api'
import { AiEvidence } from './AiEvidence'

const TONE = { medium: 'bg-amber-50 text-amber-800 ring-amber-200', low: 'bg-slate-50 text-slate-700 ring-slate-200', none: 'bg-slate-100 text-slate-500 ring-slate-200' }

export function LeakFindings({ findings, missing }: { findings: LeakFinding[]; missing: string[] }) {
  return (
    <div className="mb-3 space-y-2">
      {!findings.length && <p className="text-[12.5px] text-slate-500">No pressure drop or flow change currently points to a location.</p>}
      {findings.map((f) => (
        <article key={f.site} className="rounded-lg border border-slate-200 p-3 text-[12.5px] text-slate-700">
          <div className="flex flex-wrap items-center gap-2">
            <Link to={`/sites/${f.site}`} className="text-[13.5px] font-semibold text-ink underline">{f.name}</Link>
            <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${TONE[f.confidence]}`}>{f.confidence === 'none' ? 'no confidence' : `${f.confidence} confidence`}</span>
          </div>
          <p className="mt-1 font-medium">{f.issue}</p>
          {f.signals.slice(0, 2).map((s) => <p key={`${s.kind}-${s.device}`} className="text-slate-600">{s.text} · {s.device}</p>)}
          <p className="mt-1"><b>Next step:</b> {f.action}</p>
          <details className="mt-1 text-[11.5px] text-slate-600">
            <summary className="cursor-pointer font-semibold text-slate-500">Evidence and other causes</summary>
            <p className="mt-1">{f.why}</p>
            {f.signals.map((s) => <p key={`${s.kind}-${s.device}`}>{s.text} · <Link className="underline" to={`/devices/${s.device}`}>{s.device}</Link> · {s.trust.replace('_', ' ')}</p>)}
            {f.causes.map((c) => <p key={c.cause} className={c.seen ? 'text-amber-700' : ''}>{c.seen ? 'Possible' : 'Not seen'}: {c.cause}. {c.detail}</p>)}
            {f.villages.length > 0 && <p>Verified service area villages: {f.villages.join(', ')}</p>}
            {f.limitations.map((l) => <p key={l} className="text-amber-700">{l}</p>)}
            <AiEvidence site={f.site} />
          </details>
          {f.incidents.map((i) => (
            <p key={i.ref} className="mt-1 text-[11.5px]">
              <Link className="font-semibold underline" to={`/incidents/${i.ref}`}>{i.ref}</Link>{' '}
              {i.status === 'closed' ? `closed, engineer recorded: ${i.confirmed_cause}` : `open, not field-confirmed: ${i.title}`}
            </p>
          ))}
        </article>
      ))}
      {missing.length > 0 && (
        <details className="text-[11.5px] text-slate-500">
          <summary className="cursor-pointer">Non-revenue water: not calculated</summary>
          {missing.map((m) => <p key={m}>{m}</p>)}
        </details>
      )}
    </div>
  )
}
