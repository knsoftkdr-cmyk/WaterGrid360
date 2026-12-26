import { Bot, ChevronDown, Loader2, SendHorizontal, Sparkles, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { agents, type AnswerCheck, type SecondCheck, type ToolCall } from '../api'
import { useLoad } from '../hooks'
import { getLang, tr } from '../i18n'
import { CheckBadge } from './CheckBadge'

type Msg = { role: 'user' | 'assistant'; text: string; tools?: ToolCall[]; error?: boolean; check?: AnswerCheck; numbers?: { checked: number; not_found: string[] }; second?: SecondCheck | null; asOf?: string; ver?: string }

const EXAMPLES_TE = [
  'గత 7 రోజుల్లో యాడికి పంప్ హౌస్ ఒక్క m³ కు ఎంత విద్యుత్ వాడింది?',
  'ఎక్కలూరులో కరెంట్ వాడుతున్నా ప్రవాహం ఎందుకు సున్నా?',
  'ఈ వారం ఏ రిజర్వాయర్లు దాదాపు ఖాళీ అయ్యాయి?',
  'ఇప్పుడు ఏ హెచ్చరికలు తెరిచి ఉన్నాయి?',
]
const EXAMPLES = [
  'How much energy did Yadiki pump house use per m³ in the last 7 days?',
  'Why does Ekkaluru show power but no flow?',
  'Which reservoirs were nearly empty this week?',
  'Which alerts are open right now?',
]
const TOOL_LABEL: Record<string, string> = {
  list_sites: 'site list', site_status: 'latest readings', tag_history: 'reading history', daily_operations: 'daily operations',
  list_alerts: 'alerts', list_incidents: 'incidents', incident_detail: 'incident', quality_issues: 'data-quality issues', pump_status: 'pump status', open_page: 'open page', network_links: 'network links',
}

const SECOND_LABEL: Record<SecondCheck['verdict'], string> = {
  agree: 'Second model agrees', disagree: 'Second model disagrees. Verify before acting',
  unsure: 'Second model is not sure', unavailable: 'Second model check not available',
}

/** Floating "Ask WaterGrid" assistant. Answers come only from WaterGrid data through read-only tools. */
export function AskWaterGrid() {
  const status = useLoad(agents.status, null)
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }) }, [msgs, busy])

  const send = async (text: string) => {
    const question = text.trim()
    if (!question || busy) return
    const history = msgs.filter((m) => !m.error).map((m) => ({ role: m.role, text: m.text }))
    setMsgs((m) => [...m, { role: 'user', text: question }])
    setQ('')
    setBusy(true)
    try {
      const r = await agents.ask(question, history, getLang())
      const tools = r?.tools ?? []
      setMsgs((m) => [...m, { role: 'assistant', text: r?.answer || tr('No answer came back. Please ask again.'), tools, check: r?.check, numbers: r?.verification, second: r?.second_model, asOf: (r as { data_as_of?: string })?.data_as_of, ver: versionText(r) }])
      const opened = tools.find((t) => t.tool === 'open_page' && t.ok)
      if (opened) navigate(opened.args.page === 'overview' ? '/' : `/${opened.args.page}`)
    } catch (e) {
      setMsgs((m) => [...m, { role: 'assistant', text: (e as Error)?.message || String(e), error: true }])
    } finally {
      setBusy(false)
    }
  }

  const enabled = status.data?.enabled
  return createPortal(
    <>
      {!open && (
        <button type="button" onClick={() => setOpen(true)}
          className="fixed bottom-5 right-5 z-[55] flex items-center gap-2 rounded-full bg-gradient-to-r from-navy to-water-600 px-4 py-3 text-[13.5px] font-semibold text-white shadow-xl transition hover:scale-[1.03]">
          <Sparkles size={17} /> {tr('Ask WaterGrid')}
        </button>
      )}
      {open && (
        <div className="fixed bottom-5 right-5 z-[55] flex h-[min(620px,calc(100vh-110px))] w-[min(420px,calc(100vw-24px))] flex-col overflow-hidden rounded-2xl bg-white shadow-2xl ring-1 ring-slate-200">
          <div className="flex items-center gap-2 bg-gradient-to-r from-navy to-water-600 px-4 py-3 text-white">
            <Bot size={18} />
            <div className="flex-1 leading-tight">
              <p className="text-[14px] font-semibold">{tr('Ask WaterGrid')}</p>
              <p className="text-[11px] text-white/70">{tr('AI assistant · answers from scheme data · read-only')}</p>
            </div>
            {msgs.length > 0 && <button type="button" onClick={() => setMsgs([])} className="rounded px-2 py-1 text-[11px] text-white/80 hover:bg-white/10">{tr('Clear')}</button>}
            <button type="button" onClick={() => setOpen(false)} className="rounded p-1 hover:bg-white/10" aria-label="Close"><X size={17} /></button>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto bg-slate-50/70 p-3">
            {status.data && !enabled && (
              <p className="rounded-lg bg-amber-50 p-3 text-[12.5px] text-amber-800">AI agents are not set up yet: the server needs a GEMINI_API_KEY in its .env file.</p>
            )}
            {msgs.length === 0 && enabled && (
              <div className="space-y-2">
                <p className="text-[12.5px] text-slate-500">{tr('Ask about flows, energy, levels, alerts or incidents. For example:')}</p>
                {(getLang() === 'te' ? EXAMPLES_TE : EXAMPLES).map((e) => (
                  <button key={e} type="button" onClick={() => send(e)}
                    className="block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-[12.5px] text-slate-700 hover:border-water-400 hover:bg-water-50">{e}</button>
                ))}
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={m.role === 'user' ? 'flex justify-end' : ''}>
                <div data-notranslate className={`max-w-[88%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed ${
                  m.role === 'user' ? 'rounded-br-sm bg-navy text-white'
                  : m.error ? 'rounded-bl-sm bg-red-50 text-red-700 ring-1 ring-red-200'
                  : 'rounded-bl-sm bg-white text-ink shadow-sm ring-1 ring-slate-200'}`}>
                  {String(m.text ?? '').replace(/\*\*(.+?)\*\*/g, '$1')}
                  <CheckBadge check={m.check} />
                  {m.numbers && m.numbers.checked > 0 && (
                    <p className={`mt-2 text-[11px] ${m.numbers.not_found.length ? 'text-amber-700' : 'text-emerald-700'}`}>
                      {m.numbers.not_found.length
                        ? `Number check: not found in the data: ${m.numbers.not_found.join(', ')}. Verify before acting.`
                        : `Number check: all ${m.numbers.checked} numbers are in the data checked.`}
                    </p>
                  )}
                  {m.second && (
                    <p className={`mt-1 text-[11px] ${m.second.verdict === 'agree' ? 'text-emerald-700' : m.second.verdict === 'disagree' ? 'text-amber-700' : 'text-slate-500'}`}>
                      {SECOND_LABEL[m.second.verdict]} ({m.second.model}){m.second.verdict !== 'agree' && m.second.reason ? `: ${m.second.reason}` : ''}
                    </p>
                  )}
                  {m.tools && m.tools.length > 0 && <Sources tools={m.tools} asOf={m.asOf} ver={m.ver} />}
                </div>
              </div>
            ))}
            {busy && <p className="flex items-center gap-2 text-[12.5px] text-slate-500"><Loader2 size={14} className="animate-spin" />{tr('Checking the data…')}</p>}
            <div ref={end} />
          </div>

          <form onSubmit={(e) => { e.preventDefault(); send(q) }} className="border-t border-slate-200 bg-white p-2.5">
            <div className="flex items-end gap-2">
              <textarea value={q} onChange={(e) => setQ(e.target.value)} rows={2} maxLength={1000} disabled={!enabled}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(q) } }}
                placeholder={tr('Ask in English or Telugu…')} className="flex-1 resize-none rounded-lg border border-slate-200 px-3 py-2 text-[13px] outline-none focus:border-water-500 disabled:bg-slate-50" />
              <button type="submit" disabled={busy || !q.trim() || !enabled} aria-label="Send"
                className="rounded-lg bg-navy p-2.5 text-white hover:bg-water-600 disabled:opacity-40"><SendHorizontal size={17} /></button>
            </div>
            <p className="mt-1.5 px-1 text-[10.5px] text-slate-400">{tr('AI can be wrong: check the sources before acting. It cannot operate pumps or valves.')}</p>
          </form>
        </div>
      )}
    </>,
    document.body,
  )
}

function argText(args: ToolCall['args'] | null | undefined): string {
  const vals = Object.values(args ?? {}).map((v) => (v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v)))
  return vals.length ? ` · ${vals.join(', ')}` : ''
}

function versionText(r: unknown): string | undefined {
  const x = r as { model?: string; versions?: { rules: string; prompts: string } } | null | undefined
  return x?.versions ? `${x.model} · rules ${x.versions.rules} · prompts ${x.versions.prompts}` : undefined
}

function Sources({ tools, asOf, ver }: { tools: ToolCall[]; asOf?: string; ver?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-2 border-t border-slate-100 pt-1.5">
      <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1 text-[11px] text-slate-400 hover:text-slate-600">
        <ChevronDown size={12} className={open ? 'rotate-180' : ''} /> Data checked ({tools.length})
      </button>
      {open && (
        <ul className="mt-1 space-y-0.5 text-[11px] text-slate-500">
          {asOf && <li>Data up to: {asOf}</li>}
          {ver && <li>Version: {ver}</li>}
          {tools.map((t, i) => {
            const x = t as ToolCall & { found?: string; sites?: string[]; repeat?: boolean }
            return (
              <li key={i}>
                {x.repeat ? '↺ already checked:' : t.ok ? '✓' : '✗'} {TOOL_LABEL[t.tool] ?? t.tool}{argText(t.args)}
                {x.found && <div className="pl-3">Found: {x.found}</div>}
                {x.sites && x.sites.length > 0 && <div className="pl-3">Sites: {x.sites.join(', ')}</div>}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
