import { Bot, CheckCircle2, Loader2, Sparkles, XCircle } from 'lucide-react'
import { useState } from 'react'
import { agents, type Suggestion } from '../api'
import { useAuth, usePeople } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'
import { AiEvidence } from './AiEvidence'
import { CheckBadge } from './CheckBadge'
import { Card, Notice } from './ui'

const LIKELY: Record<string, string> = {
  high: 'bg-red-50 text-red-700 ring-red-200', medium: 'bg-amber-50 text-amber-700 ring-amber-200', low: 'bg-slate-50 text-slate-600 ring-slate-200',
}

/** Incident Investigator: the AI reads the data and suggests causes and field checks; an engineer accepts or rejects. */
export function AiInvestigation({ incidentRef, working, onChanged }: { incidentRef: string; working: boolean; onChanged: () => void }) {
  const { can } = useAuth()
  const [tick, setTick] = useState(0)
  const list = useLoad(() => agents.suggestions(incidentRef), `${incidentRef}|${tick}`)
  const status = useLoad(agents.status, null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const investigate = async () => {
    setBusy(true)
    setErr(null)
    try {
      await agents.investigate(incidentRef)
      setTick((t) => t + 1)
      onChanged()
    } catch (e) {
      setErr((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const items = list.data ?? []
  const pending = items.some((s) => s.status === 'pending')
  const action = can('incident.work') && working && status.data?.enabled && !pending ? (
    <button type="button" onClick={investigate} disabled={busy}
      className="flex items-center gap-1.5 rounded-md bg-gradient-to-r from-navy to-water-600 px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-60">
      {busy ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />} {busy ? 'Investigating… (up to a minute)' : items.length ? 'Investigate again' : tr('Investigate with AI')}
    </button>
  ) : null

  return (
    <Card title={<><Bot size={14} /> {tr('AI investigation')}</>} action={action}>
      {err && <Notice kind="error">{err}</Notice>}
      {status.data && !status.data.enabled && <p className="text-[12.5px] text-slate-500">AI agents are not set up on the server yet (GEMINI_API_KEY).</p>}
      {items.length === 0 && status.data?.enabled && !busy && (
        <p className="text-[12.5px] text-slate-500">The AI reads this site's readings, operations, alerts and data-quality issues and suggests probable causes and field checks. It changes nothing: an engineer reviews the suggestion.</p>
      )}
      <div className="space-y-4">
        {items.map((s) => <SuggestionView key={s.id} incidentRef={incidentRef} s={s} onDone={() => { setTick((t) => t + 1); onChanged() }} />)}
      </div>
    </Card>
  )
}

function SuggestionView({ s, incidentRef, onDone }: { s: Suggestion; incidentRef: string; onDone: () => void }) {
  const { can } = useAuth()
  const { nameOf } = usePeople()
  const c = s.content
  const [pick, setPick] = useState<number[]>(c.suggested_work_orders.map((_, n) => n))
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const decide = async (accept: boolean) => {
    setBusy(true)
    setErr(null)
    try {
      await agents.decide(s.id, { accept, note: note.trim() || undefined, work_orders: accept ? pick : [] })
      onDone()
    } catch (e) {
      setErr((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const open = s.status === 'pending'
  return (
    <div className={`rounded-lg border p-4 ${open ? 'border-water-200 bg-water-50/40' : 'border-slate-200 opacity-90'}`}>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[11.5px] text-slate-500">
        <span className={`rounded-full px-2 py-0.5 font-semibold ring-1 ${s.status === 'accepted' ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : s.status === 'rejected' ? 'bg-slate-100 text-slate-600 ring-slate-200' : 'bg-amber-50 text-amber-700 ring-amber-200'}`}>
          {s.status === 'pending' ? 'Waiting for review' : s.status}
        </span>
        <span>Requested by {nameOf(s.requested_by)} · {formatIST(s.created_at)} · {s.model} · {s.tool_calls.length} data checks</span>
      </div>
      <p className="text-[13.5px] font-medium text-ink">{c.summary}</p>
      <CheckBadge check={c.check} />
      {c.safety_note && <p className="mt-2 rounded-md bg-red-50 p-2 text-[12.5px] text-red-700">⚠ {c.safety_note}</p>}

      {c.probable_causes.length > 0 && <h4 className="mt-3 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">Probable causes (AI-suspected, not engineer-confirmed)</h4>}
      <ol className="mt-1 space-y-2">
        {c.probable_causes.map((p, n) => (
          <li key={n} className="text-[13px]">
            <span className="font-medium">{n + 1}. {p.cause}</span>{' '}
            <span className={`ml-1 rounded-full px-1.5 py-0.5 text-[10.5px] font-semibold ring-1 ${LIKELY[p.likelihood]}`}>{p.likelihood}</span>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[12px] text-slate-600">{p.evidence.map((e, k) => <li key={k}>{e}</li>)}</ul>
          </li>
        ))}
      </ol>

      <p className="mt-2 text-[11px] text-slate-500">Likelihood is the AI's own rating of each cause; the cited evidence is listed under it.</p>
      <AiEvidence incident={incidentRef} until={s.created_at} />

      {c.suggested_work_orders.length > 0 && <h4 className="mt-3 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">Suggested field checks</h4>}
      <ul className="mt-1 space-y-1.5">
        {c.suggested_work_orders.map((w, n) => (
          <li key={n} className="flex items-start gap-2 text-[13px]">
            {open && can('incident.assign') && (
              <input type="checkbox" className="mt-1" checked={pick.includes(n)}
                onChange={(e) => setPick(e.target.checked ? [...pick, n] : pick.filter((x) => x !== n))} />
            )}
            <span><span className="font-medium">{w.task}</span>{w.why && <span className="text-slate-500"> — {w.why}</span>}</span>
          </li>
        ))}
      </ul>

      {c.data_gaps.length > 0 && (
        <>
          <h4 className="mt-3 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">Data gaps</h4>
          <ul className="mt-1 list-disc pl-5 text-[12px] text-slate-600">{c.data_gaps.map((g, k) => <li key={k}>{g}</li>)}</ul>
        </>
      )}

      {!open && (
        <p className="mt-3 text-[12px] text-slate-500">
          {s.status === 'accepted' ? <CheckCircle2 size={13} className="mr-1 inline text-emerald-600" /> : <XCircle size={13} className="mr-1 inline" />}
          {s.status} by {s.decided_by ? nameOf(s.decided_by) : '—'}{s.decided_at && ` · ${formatIST(s.decided_at)}`}{s.decision_note && ` · “${s.decision_note}”`}
        </p>
      )}
      {open && can('incident.assign') && (
        <div className="mt-3 border-t border-slate-200 pt-3">
          {err && <Notice kind="error">{err}</Notice>}
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} placeholder="Note (required to reject)"
            className="mb-2 w-full rounded-md border border-slate-200 px-3 py-1.5 text-[13px] outline-none focus:border-water-500" />
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy} onClick={() => decide(true)}
              className="rounded-md bg-emerald-600 px-3 py-1.5 text-[12.5px] font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              Accept{pick.length > 0 && ` and create ${pick.length} work order${pick.length > 1 ? 's' : ''}`}
            </button>
            <button type="button" disabled={busy || !note.trim()} onClick={() => decide(false)}
              className="rounded-md border border-slate-300 px-3 py-1.5 text-[12.5px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Reject</button>
          </div>
          <p className="mt-1.5 text-[11px] text-slate-400">AI can be wrong: check the evidence. Accepting only records your decision and creates the work orders you ticked.</p>
        </div>
      )}
      {open && !can('incident.assign') && <p className="mt-3 text-[12px] text-slate-500">An engineer will review this suggestion.</p>}
    </div>
  )
}
