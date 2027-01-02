import { useState, type ReactNode } from 'react'
import { evidenceFiles, workflow, type FlowItem } from '../api'
import { formatIST, useLoad } from '../hooks'
import { tr } from '../i18n'
import { Loading, Notice } from './ui'

export const inputCls = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
export const words = (s: string) => { const t = s.replaceAll('_', ' '); return t.charAt(0).toUpperCase() + t.slice(1) }
export const day = (iso: string) => iso.slice(0, 10)

export function Field({ label, children, className = '' }: { label: string; children: ReactNode; className?: string }) {
  return <label className={`block text-xs text-slate-500 ${className}`}><span className="mb-1 block">{tr(label)}</span>{children}</label>
}

export function Btn({ children, onClick, disabled, title, plain = false, type = 'button' }: { children: ReactNode; onClick?: () => void; disabled?: boolean; title?: string; plain?: boolean; type?: 'button' | 'submit' }) {
  return (
    <button type={type} onClick={onClick} disabled={disabled} title={title}
      className={`whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-50 ${plain ? 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50' : 'bg-water-600 text-white hover:bg-water-700'}`}>
      {typeof children === 'string' ? tr(children) : children}
    </button>
  )
}

const TONE: Record<string, string> = { good: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', wait: 'bg-amber-50 text-amber-700 ring-amber-600/20', bad: 'bg-red-50 text-red-700 ring-red-600/20', none: 'bg-slate-100 text-slate-600 ring-slate-500/20' }
const STATE_TONE: Record<string, string> = { approved: 'good', published: 'good', verified: 'good', confirmed: 'good', corrected: 'good', closed: 'good', active: 'good', rejected: 'bad', wrong: 'bad', retired: 'none' }
export function State({ value, label }: { value: string; label?: string }) {
  return <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE[STATE_TONE[value] ?? 'wait']}`}>{label ?? words(value)}</span>
}

export function Grid({ head, children, empty }: { head: string[]; children: ReactNode[]; empty: string }) {
  if (children.length === 0) return <p className="py-4 text-sm text-slate-500">{tr(empty)}</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs text-slate-500"><tr>{head.map((h, i) => <th key={i} className="px-3 py-2 font-semibold">{tr(h)}</th>)}</tr></thead>
        <tbody className="divide-y divide-slate-100 [&_td]:px-3 [&_td]:py-2 [&_td]:align-top">{children}</tbody>
      </table>
    </div>
  )
}

/** Runs an action, keeps its error for the page, and counts successes so lists reload. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  const run = async <T,>(action: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true)
    setError('')
    try {
      const out = await action()
      setVersion((v) => v + 1)
      return out
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, version, run }
}

export function ErrorLine({ children }: { children?: string }) {
  return children ? <div role="alert" className="my-3"><Notice kind="error">{children}</Notice></div> : null
}

/** The approval box of one workflow item: its state, what this person can do, and the full history. */
export function Approval({ flowRef, onChanged }: { flowRef: string; onChanged?: (item: FlowItem) => void }) {
  const act = useAction()
  const [note, setNote] = useState('')
  const { data, error } = useLoad(() => workflow.item(flowRef), `${flowRef}-${act.version}`)
  if (error) return <Notice kind="error">{error}</Notice>
  if (!data) return <Loading />
  const go = async (action: string) => {
    const done = await act.run(() => workflow.move(flowRef, action, note.trim() || undefined))
    if (done) { setNote(''); onChanged?.(done) }
  }
  const mine = data.moves.filter((m) => !m.blocked)
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <State value={data.state} label={data.state_label} />
        {data.overdue && <span className="text-xs font-semibold text-red-600">{tr('Time limit passed')}</span>}
        <span className="text-xs text-slate-500">{data.ref} · {data.template_name}, {tr('version')} {data.template_version}{data.assigned_to && ` · ${data.assigned_to}`}</span>
      </div>
      {data.dpr && (
        <div className="space-y-2 rounded-lg bg-slate-50 p-3">
          <b className="font-semibold">{data.title}</b>
          <p className="text-slate-600">{data.dpr.purpose}</p>
          <p className="text-slate-600">{tr('Site')}: {data.dpr.site_name ?? tr('Not given')}</p>
          <p className="text-slate-600">{tr('Estimated cost')}: {data.dpr.estimated_cost === null ? tr('Not given') : `₹${data.dpr.estimated_cost.toLocaleString('en-IN')}`}</p>
          <Btn plain disabled={act.busy} onClick={() => act.run(() => evidenceFiles.open('dpr', data.ref, data.dpr!.filename))}>Download DPR (PDF)</Btn>
        </div>
      )}
      {mine.length > 0 && (
        <>
          <textarea className={inputCls} rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} aria-label={tr('Note')}
              placeholder={tr('Note (needed when you return or reject)')} />
          <div className="flex flex-wrap gap-2">
            {mine.map((m, i) => (
              <Btn key={m.action} plain={i > 0} disabled={act.busy || (m.note_required && !note.trim())} onClick={() => go(m.action)}>{m.label}</Btn>
            ))}
          </div>
        </>
      )}
      {data.moves.length > 0 && mine.length === 0 && <p className="text-slate-600">{tr('Sent. Another person must decide this. You will be notified.')}</p>}
      <ErrorLine>{act.error}</ErrorLine>
      <ol className="space-y-1.5 border-l-2 border-slate-200 pl-3">
        {data.events?.map((e, i) => (
          <li key={i}><b className="font-medium">{words(e.action)}</b> · {e.to_label} <span className="text-xs text-slate-500">{e.actor}, {formatIST(e.at)}</span>
            {e.note && <div className="text-slate-600">{e.note}</div>}</li>
        ))}
      </ol>
    </div>
  )
}
