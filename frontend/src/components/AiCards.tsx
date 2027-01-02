import { Bot, ChevronDown, Loader2, RefreshCw, ShieldAlert } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { agents, type Briefing, type DataTrust, type MemoryText, type Tank, type Triage, type TriageGroup } from '../api'
import { useAuth, usePeople } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { getLang, tr } from '../i18n'
import { AiEvidence } from './AiEvidence'
import { LeakFindings } from './LeakFindings'
import { CheckBadge } from './CheckBadge'
import { Card, Notice } from './ui'

/** Renders the model's simple markdown (bullets and **bold**) without injecting HTML. */
function Md({ text }: { text: string }) {
  return (
    <div data-notranslate className="space-y-1 text-[13px] leading-relaxed text-ink">
      {text.split('\n').filter((l) => l.trim()).map((line, n) => {
        const indent = line.match(/^\s*/)![0].length >= 2
        const bullet = /^\s*[-*•]\s+/.test(line)
        const body = line.replace(/^\s*[-*•]\s+/, '').split(/\*\*(.+?)\*\*/g)
          .map((part, k) => (k % 2 ? <b key={k} className="font-semibold">{part}</b> : part))
        return bullet
          ? <p key={n} className={`flex gap-2 ${indent ? 'pl-5 text-slate-600' : ''}`}><span className="text-water-500">•</span><span>{body}</span></p>
          : <p key={n}>{body}</p>
      })}
    </div>
  )
}

/** Task 53: what data an agent card used, the fixed rule behind it, and what the AI adds. */
function Why({ data, rule, upTo }: { data: string; rule: string; upTo?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="mb-2 text-[11.5px] text-slate-500">
      <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1 text-slate-400 hover:text-slate-600">
        <ChevronDown size={12} className={open ? 'rotate-180' : ''} /> How was this decided?
      </button>
      {open && (
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          <li>Data used: {data}{upTo ? ` (up to ${upTo})` : ''}</li>
          <li>Rule: {rule}</li>
          <li>The AI only writes the summary and suggested actions. It does not change the states.</li>
        </ul>
      )}
    </div>
  )
}

function useAgentRun<T>(load: () => Promise<T | null>, make: () => Promise<unknown>) {
  const [tick, setTick] = useState(0)
  const res = useLoad(load, tick)
  const status = useLoad(agents.status, null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const run = async () => {
    setBusy(true)
    setErr(null)
    try {
      await make()
      setTick((t) => t + 1)
    } catch (e) {
      setErr((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return { data: res.data, loading: res.loading, enabled: !!status.data?.enabled, busy, err, run, reload: () => setTick((t) => t + 1) }
}

function RunButton({ busy, has, onClick, label }: { busy: boolean; has: boolean; onClick: () => void; label: string }) {
  return (
    <button type="button" onClick={onClick} disabled={busy}
      className="flex items-center gap-1.5 rounded-md bg-gradient-to-r from-navy to-water-600 px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-60">
      {busy ? <Loader2 size={14} className="animate-spin" /> : has ? <RefreshCw size={13} /> : <Bot size={14} />}
      {busy ? 'Working… (up to a minute)' : tr(has ? 'Refresh' : label)}
    </button>
  )
}

function Meta({ r, children }: { r: { created_by: string; created_at?: string; model: string; data_as_of: string }; children?: ReactNode }) {
  const { nameOf } = usePeople()
  return (
    <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">
      AI · {r.model} · made by {nameOf(r.created_by)}{r.created_at && ` · ${formatIST(r.created_at)}`} · data up to {r.data_as_of}. {children}
      AI can be wrong: check before acting.
    </p>
  )
}

/** Daily Briefing on the Overview page: yesterday's supply and energy, what needs attention, in English and Telugu. */
export function BriefingCard() {
  const { can } = useAuth()
  const a = useAgentRun<Briefing>(agents.briefing, agents.newBriefing)
  const [lang, setLang] = useState<'english' | 'telugu'>(getLang() === 'te' ? 'telugu' : 'english')
  const [open, setOpen] = useState(true)
  const b = a.data
  if (!a.enabled && !b) return null
  return (
    <Card className="mt-6" title={<><Bot size={14} /> {tr('AI daily briefing')}</>} action={
      <div className="flex items-center gap-2">
        {b && (
          <div className="flex overflow-hidden rounded-md border border-slate-200 text-[12px]">
            {(['english', 'telugu'] as const).map((l) => (
              <button key={l} type="button" onClick={() => setLang(l)}
                className={`px-2.5 py-1 ${lang === l ? 'bg-navy text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}>{l === 'english' ? 'English' : 'తెలుగు'}</button>
            ))}
          </div>
        )}
        {a.enabled && can('incident.work') && <RunButton busy={a.busy} has={!!b} onClick={a.run} label="Make today's briefing" />}
        {b && <button type="button" onClick={() => setOpen(!open)} aria-label="Show or hide" className="rounded p-1 text-slate-400 hover:bg-slate-100"><ChevronDown size={16} className={open ? 'rotate-180' : ''} /></button>}
      </div>
    }>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      {!b && !a.busy && <p className="text-[12.5px] text-slate-500">The AI summarises yesterday's water supply and energy, open alerts and incidents, overdue work orders and faulty sensors, in English and Telugu.</p>}
      {b && open && <><Md text={b[lang] || b.english} /><CheckBadge check={b.check} /><Meta r={b} /></>}
    </Card>
  )
}

const TANK: Record<Tank['state'], [string, string]> = {
  low: ['Low', 'bg-red-50 text-red-700 ring-red-200'],
  overflow: ['Overflow risk', 'bg-orange-50 text-orange-700 ring-orange-200'],
  check_sensor: ['Check sensor', 'bg-amber-50 text-amber-700 ring-amber-200'],
  no_recent_data: ['No recent data', 'bg-slate-100 text-slate-600 ring-slate-200'],
  ok: ['OK', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
}

/** Tank management on the Overview page: tank states from fixed rules, with AI advice on what to do. */
export function TankCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.tanks, agents.newTankAdvice)
  const [all, setAll] = useState(false)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  const attention = d.tanks.filter((t) => t.state !== 'ok' || (t.hours_to_low !== null && t.hours_to_low <= 12))
  const shown = all ? d.tanks : attention
  return (
    <Card className="mt-6" title={<><Bot size={14} /> {tr('Tank management')}</>}
      action={a.enabled && can('incident.work') && attention.length ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{attention.length} of {d.tanks.length} tanks need attention · data up to {d.data_as_of}</p>
      <Why data="tank and sump level readings" rule="Fixed rules set each tank state. A tank needs attention if it is not OK or may run low within 12 hours." upTo={d.data_as_of} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <ul className="divide-y divide-slate-100">
        {shown.map((t) => {
          const [label, cls] = TANK[t.state]
          const tip = t.state === 'ok' && !(t.hours_to_low !== null && t.hours_to_low <= 12)
            ? undefined : advice?.actions.find((x) => x.site === t.site && x.tag === t.tag)?.action
          return (
            <li key={`${t.site}-${t.tag}`} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{t.name}</b>
                <span className="text-slate-500">{t.tag}</span>
                <span className="ml-auto text-ink">{t.level === null ? '—' : `${t.level} ${t.unit ?? 'm'}`}</span>
                {t.change_6h !== null && <span className="text-slate-400">{t.change_6h > 0 ? '+' : ''}{t.change_6h} in 6 h</span>}
                {t.hours_to_low !== null && t.hours_to_low <= 12 && <span className="font-semibold text-red-700">low in about {t.hours_to_low} h</span>}
              </div>
              {tip && <><p className="mt-1 text-[12.5px] text-slate-600"><b>AI suggestion:</b> {tip}</p><AiEvidence site={t.site} until={advice?.created_at} /></>}
            </li>
          )
        })}
      </ul>
      <button type="button" onClick={() => setAll(!all)} className="mt-2 text-[12px] text-slate-500 underline">{all ? 'Show only tanks needing attention' : 'Show all tanks'}</button>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const QUALITY = {
  outside: ['Outside limit', 'bg-red-50 text-red-700 ring-red-200'],
  check_sensor: ['Check sensor', 'bg-amber-50 text-amber-700 ring-amber-200'],
  no_recent_data: ['No recent data', 'bg-slate-100 text-slate-600 ring-slate-200'],
  ok: ['Within limit', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
  raw: ['Raw water', 'bg-sky-50 text-sky-700 ring-sky-200'],
}

/** Water quality on the WTP page: readings checked by fixed rules, with AI advice on what to do. */
export function QualityCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.waterQuality, agents.newQualityAdvice)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  const attention = d.readings.filter((r) => r.state !== 'ok' && r.state !== 'raw')
  return (
    <Card className="mt-5" title={<><Bot size={14} /> {tr('Water quality')}</>}
      action={a.enabled && can('incident.work') ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{attention.length} of {d.readings.length} readings need attention · data up to {d.data_as_of}</p>
      <Why data="water quality readings" rule="Fixed rules check each reading against its limit and mark suspect or old readings." upTo={d.data_as_of} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <ul className="divide-y divide-slate-100">
        {d.readings.map((r) => {
          const [label, cls] = QUALITY[r.state]
          const tip = r.state === 'ok' || r.state === 'raw' ? undefined : advice?.actions.find((x) => x.device === r.device && x.tag === r.tag)?.action
          const limit = r.high_limit === null ? null : r.low_limit === null ? `up to ${r.high_limit}` : `${r.low_limit} to ${r.high_limit}`
          return (
            <li key={`${r.device}-${r.tag}`} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{r.tag}</b>
                <span className="text-slate-500">{r.water} water</span>
                <span className="ml-auto text-ink">{r.value === null ? '—' : `${r.value} ${r.unit ?? ''}`}</span>
                {limit && <span className="text-slate-400">limit {limit}</span>}
                {r.min_24h !== null && <span className="text-slate-400">24 h: {r.min_24h} to {r.max_24h}</span>}
              </div>
              {tip && <><p className="mt-1 text-[12.5px] text-slate-600"><b>AI suggestion:</b> {tip}</p><AiEvidence devices={[r.device]} until={advice?.created_at} /></>}
            </li>
          )
        })}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check with a field test.</p>}
    </Card>
  )
}

const CHECK = {
  ok: ['OK', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
  attention: ['Attention', 'bg-red-50 text-red-700 ring-red-200'],
  no_data: ['Not enough data', 'bg-slate-100 text-slate-600 ring-slate-200'],
}

/** Treatment intelligence on the WTP page: plant checks from fixed rules, with AI advice. */
export function TreatmentCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.treatment, agents.newTreatmentAdvice)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  return (
    <Card className="mt-5" title={<><Bot size={14} /> {tr('Treatment intelligence')}</>}
      action={a.enabled && can('incident.work') ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{d.checks.filter((c) => c.state !== 'ok').length} of {d.checks.length} checks need attention · data up to {d.data_as_of}</p>
      <Why data="treatment plant readings" rule="Fixed rules mark each plant check as OK, attention or not enough data." upTo={d.data_as_of} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <ul className="divide-y divide-slate-100">
        {d.checks.map((c) => {
          const [label, cls] = CHECK[c.state]
          const tip = c.state === 'ok' ? undefined : advice?.actions.find((x) => x.name === c.name)?.action
          return (
            <li key={c.name} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{c.name}</b>
                <span className="ml-auto text-ink">{c.text}</span>
              </div>
              {tip && <p className="mt-1 text-[12.5px] text-slate-600">{tip}</p>}
            </li>
          )
        })}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const ENERGY = {
  high: ['High use', 'bg-red-50 text-red-700 ring-red-200'],
  no_data: ['Not enough data', 'bg-slate-100 text-slate-600 ring-slate-200'],
  normal: ['Normal', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
}

/** Energy optimisation on the Analytics page: each station against its own usual kWh per m3, with AI advice. */
export function EnergyCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.energy, agents.newEnergyAdvice)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  return (
    <Card className="mt-5 mb-5" title={<><Bot size={14} /> {tr('Energy optimisation')}</>}
      action={a.enabled && can('incident.work') && d.stations.length ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{d.stations.filter((s) => s.state === 'high').length} of {d.stations.length} stations use more than {d.high_pct}% above their usual energy per m³ (last 14 days)</p>
      <Why data="energy used and water pumped at each station" rule={`A station is compared with its own usual energy per m³. High means more than ${d.high_pct}% above usual.`} upTo={d.data_as_of} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <ul className="divide-y divide-slate-100">
        {d.stations.map((s) => {
          const [label, cls] = ENERGY[s.state]
          const tip = s.state === 'normal' ? undefined : advice?.actions.find((x) => x.site === s.site)?.action
          return (
            <li key={s.site} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{s.name}</b>
                <span className="ml-auto text-ink">{s.kwh_per_m3 === null ? '—' : `${s.kwh_per_m3} kWh/m³ on ${s.day}`}</span>
                {s.usual !== null && <span className="text-slate-400">usual {s.usual} ({s.change_pct! > 0 ? '+' : ''}{s.change_pct}%)</span>}
                {s.extra_kwh !== null && <span className="font-semibold text-red-700">about {s.extra_kwh} kWh extra</span>}
              </div>
              {s.state === 'no_data' && <p className="mt-1 text-[11.5px] text-slate-400">{s.note ?? `Only ${s.days_used} days with a usable figure`}</p>}
              {tip && <p className="mt-1 text-[12.5px] text-slate-600">{tip}</p>}
            </li>
          )
        })}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const SUPPLY = {
  zero: ['Zero supply', 'bg-red-50 text-red-700 ring-red-200'],
  low: ['Low supply', 'bg-amber-50 text-amber-700 ring-amber-200'],
  no_data: ['Not enough data', 'bg-slate-100 text-slate-600 ring-slate-200'],
  normal: ['Normal', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
} as const

/** Distribution intelligence on the Analytics page: each supply point against its own usual daily volume. */
export function DistributionCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.distribution, agents.newDistributionAdvice)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  const flagged = d.points.filter((p) => p.state === 'zero' || p.state === 'low').length
  return (
    <Card className="mb-5" title={<><Bot size={14} /> {tr('Distribution intelligence')}</>}
      action={a.enabled && can('incident.work') && d.points.length ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{flagged} of {d.points.length} supply points had zero or low supply on {d.day}</p>
      <Why data="daily volume at each supply point" rule="The latest full day is compared with the same point's usual daily volume." upTo={d.day} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <ul className="divide-y divide-slate-100">
        {d.points.map((p) => {
          const [label, cls] = SUPPLY[p.state]
          const tip = p.state === 'normal' ? undefined : advice?.actions.find((x) => x.site === p.site)?.action
          return (
            <li key={p.site} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{p.name}</b>
                <span className="ml-auto text-ink">{p.m3 === null ? '—' : `${p.m3} m³`}</span>
                {p.usual !== null && <span className="text-slate-400">usual {p.usual} ({p.change_pct! > 0 ? '+' : ''}{p.change_pct}%)</span>}
              </div>
              {p.note && <p className="mt-1 text-[11.5px] text-slate-400">{p.note}</p>}
              {tip && <p className="mt-1 text-[12.5px] text-slate-600">{tip}</p>}
            </li>
          )
        })}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const LEAK = {
  investigate: ['Investigate', 'bg-amber-50 text-amber-700 ring-amber-200'],
  insufficient: ['Insufficient evidence', 'bg-slate-100 text-slate-600 ring-slate-200'],
  normal: ['Normal', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
} as const

/** Leakage intelligence on the Analytics page: balance and night flow checks. Never states that a leak exists. */
export function LeakageCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.leakage, agents.newLeakageAdvice)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  return (
    <Card className="mb-5" title={<><Bot size={14} /> {tr('Leakage intelligence')}</>}
      action={a.enabled && can('incident.work') && d.items.length ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{d.items.filter((x) => x.state === 'investigate').length} of {d.items.length} checks need investigation (data up to {d.day}). No leak is confirmed.</p>
      <Why data="water balance between meters and night flow" rule="Fixed rules mark each check as investigate, insufficient evidence or normal. No leak is confirmed." upTo={d.day} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <LeakFindings findings={d.findings ?? []} missing={d.nrw?.missing ?? []} />
      <ul className="divide-y divide-slate-100">
        {d.items.map((x) => {
          const [label, cls] = LEAK[x.state]
          const tip = x.state === 'normal' ? undefined : advice?.actions.find((y) => y.code === x.code)?.action
          return (
            <li key={`${x.check}-${x.code}`} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{x.name}</b>
                <span className="text-slate-400">{x.check}</span>
              </div>
              <p className="mt-1 text-[11.5px] text-slate-500">{x.detail}</p>
              {tip && <p className="mt-1 text-[12.5px] text-slate-600">{tip}</p>}
            </li>
          )
        })}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const PRESSURE = {
  low: ['Low pressure', 'bg-amber-50 text-amber-700 ring-amber-200'],
  high: ['High pressure', 'bg-red-50 text-red-700 ring-red-200'],
  no_data: ['Not enough data', 'bg-slate-100 text-slate-600 ring-slate-200'],
  normal: ['Normal', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
} as const

/** Pressure intelligence on the Analytics page: pump and plant sensors only, each against its own usual. */
export function PressureCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.pressure, agents.newPressureAdvice)
  const d = a.data
  if (!d) return null
  const advice = d.advice
  return (
    <Card className="mb-5" title={<><Bot size={14} /> {tr('Pressure intelligence')}</>}
      action={a.enabled && can('incident.work') && d.sensors.length ? <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" /> : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      <p className="mb-2 text-[12.5px] text-slate-600">{d.sensors.filter((s) => s.state === 'low' || s.state === 'high').length} of {d.sensors.length} sensors are away from their usual pressure on {d.day}. Pumps and plant only, not the village network.</p>
      <Why data="pressure sensors at pumps and the plant" rule="The latest full day is compared with the same sensor's usual pressure." upTo={d.day} />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      <ul className="divide-y divide-slate-100">
        {d.sensors.map((s) => {
          const [label, cls] = PRESSURE[s.state]
          const tip = s.state === 'normal' ? undefined : advice?.actions.find((x) => x.id === s.id)?.action
          return (
            <li key={s.id} className="py-2">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
                <b className="font-semibold text-ink">{s.name}</b>
                <span className="text-slate-400">{s.sensor}</span>
                <span className="ml-auto text-ink">{s.bar === null ? '—' : `${s.bar} bar`}</span>
                {s.usual !== null && <span className="text-slate-400">usual {s.usual} ({s.change_pct! > 0 ? '+' : ''}{s.change_pct}%)</span>}
              </div>
              {s.note && <p className="mt-1 text-[11.5px] text-slate-400">{s.note}</p>}
              {tip && <p className="mt-1 text-[12.5px] text-slate-600">{tip}</p>}
            </li>
          )
        })}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const AGENT_FOR_AREA: Record<string, () => Promise<unknown>> = {
  'Water quality': agents.newQualityAdvice,
  Tanks: agents.newTankAdvice,
  Distribution: agents.newDistributionAdvice,
  Pressure: agents.newPressureAdvice,
  Leakage: agents.newLeakageAdvice,
  Treatment: agents.newTreatmentAdvice,
  Energy: agents.newEnergyAdvice,
}

type Step = { name: string; state: 'waiting' | 'running' | 'done' | 'failed'; error?: string; why?: string }
const STEP = { waiting: 'text-slate-400', running: 'text-water-600', done: 'text-emerald-700', failed: 'text-red-700' } as const

const PARALLEL = 3

/** Agent orchestration: runs the planned agents in parallel, then the supervisor. One failure does not stop the rest. */
function useOrchestration() {
  const [steps, setSteps] = useState<Step[]>([])
  const [running, setRunning] = useState(false)
  const start = async (plan: string[], why: Record<string, string>, last: () => Promise<unknown>) => {
    const names = [...plan.filter((n) => AGENT_FOR_AREA[n]), 'Supervisor']
    setSteps(names.map((name) => ({ name, state: 'waiting', why: why[name] })))
    setRunning(true)
    const mark = (n: number, step: Partial<Step>) => setSteps((all) => all.map((s, i) => (i === n ? { ...s, ...step } : s)))
    const runStep = async (n: number, run: () => Promise<unknown>) => {
      mark(n, { state: 'running' })
      try {
        await run()
        mark(n, { state: 'done' })
      } catch (e) {
        mark(n, { state: 'failed', error: (e as Error).message })
      }
    }
    // agents run side by side, most urgent started first; the database pool is small, so only a few at once
    let next = 0
    const worker = async () => {
      while (next < names.length - 1) {
        const n = next++
        await runStep(n, AGENT_FOR_AREA[names[n]])
      }
    }
    await Promise.all(Array.from({ length: PARALLEL }, worker))
    // the supervisor runs last, so the shared memory holds the fresh agent summaries
    await runStep(names.length - 1, last)
    setRunning(false)
  }
  return { steps, running, start }
}

/** Supervisory AI on the Overview page: what the other agents flagged, most urgent first. */
export function SupervisorCard() {
  const { can } = useAuth()
  const a = useAgentRun(agents.supervisor, agents.newSupervisorAdvice)
  const o = useOrchestration()
  const d = a.data
  if (!d) return null
  const advice = d.advice
  const conflicts = d.conflicts ?? []
  return (
    <Card className="mt-6 mb-5" title={<><Bot size={14} /> {tr('Supervisory AI')}</>}
      action={a.enabled && can('incident.work') ? (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={o.running || a.busy} onClick={() => o.start(d.plan, d.plan_why ?? {}, async () => { await agents.newSupervisorAdvice(); a.reload() })}
            className="flex items-center gap-1.5 rounded-md border border-slate-300 px-3 py-1.5 text-[12px] font-semibold text-ink disabled:opacity-60">
            {o.running && <Loader2 size={14} className="animate-spin" />}
            {o.running ? 'Running agents…' : `Run ${d.plan.length + 1} agents`}
          </button>
          {!o.running && <RunButton busy={a.busy} has={!!advice} onClick={a.run} label="Get AI advice" />}
        </div>
      ) : null}>
      {a.err && <Notice kind="error">{a.err}</Notice>}
      {o.steps.length > 0 && (
        <ol className="mb-3 space-y-0.5 text-[12px]">
          {o.steps.map((s, n) => (
            <li key={s.name} className={STEP[s.state]}>{n + 1}. {s.name}: {s.state}{s.why ? ` (${s.why})` : ''}{s.error ? ` (${s.error})` : ''}</li>
          ))}
        </ol>
      )}
      <div className="mb-3 flex flex-wrap gap-1.5">
        {d.areas.map((x) => (
          <span key={x.area} className={`rounded-full px-2 py-0.5 text-[11px] ring-1 ${x.failed || x.flagged ? 'bg-amber-50 text-amber-700 ring-amber-200' : 'bg-slate-50 text-slate-600 ring-slate-200'}`}>
            {x.area}: {x.failed ? 'check failed' : `${x.flagged} to check${x.unknown ? `, ${x.unknown} unknown` : ''}`}
          </span>
        ))}
      </div>
      {d.messages?.length ? (
        <ul className="mb-3 max-h-32 space-y-0.5 overflow-y-auto text-[12px] text-slate-600">
          {d.messages.map((m) => (
            <li key={`${m.from}-${m.to}-${m.place}`}><b className="font-semibold text-ink">{m.from} → {m.to}</b> ({m.place}): {m.text}</li>
          ))}
        </ul>
      ) : <p className="mb-3 text-[12px] text-slate-500">Agent messages: no place is flagged by two agents.</p>}
      {conflicts.length ? (
        <ul className="mb-3 space-y-1 rounded-md bg-amber-50 p-2 text-[12.5px] text-amber-800 ring-1 ring-amber-200">
          {conflicts.map((c) => (
            <li key={c.place}><b>Conflict at {c.place}:</b> more water: {c.more.join('; ')} | less water: {c.less.join('; ')}. Check {c.check_first} first; engineer decides.</li>
          ))}
        </ul>
      ) : <p className="mb-3 text-[12px] text-slate-500">Conflict check: no opposite flags or advice found.</p>}
      <Why data="findings of the other agents" rule="Each finding comes from fixed rules with a priority; priority 1 is most urgent." />
      {advice?.summary && <p className="mb-2 text-[13.5px] font-medium text-ink">{advice.summary}</p>}
      {!!advice?.actions.length && (
        <ol className="mb-3 list-decimal space-y-1 pl-5 text-[12.5px] text-slate-600">
          {advice.actions.map((x, n) => <li key={n}><b className="font-semibold text-ink">{x.title}</b>: {x.action}</li>)}
        </ol>
      )}
      <ul className="max-h-72 divide-y divide-slate-100 overflow-y-auto">
        {d.items.map((x) => (
          <li key={x.id} className="flex flex-wrap gap-2 py-1.5 text-[12.5px]">
            <span className="w-24 text-slate-400">{x.area}</span>
            <b className="font-semibold text-ink">{x.name}</b>
            <span className="ml-auto text-slate-500">{x.detail}</span>
          </li>
        ))}
      </ul>
      {advice && <p className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">AI advice from data up to {advice.data_as_of}. States come from fixed rules. AI can be wrong: check before acting.</p>}
    </Card>
  )
}

const memoryText = (t: MemoryText) => (t && typeof t === 'object' ? t.written_by_a_person : t)

/** Shared AI memory on the Overview page: what the agents are told about the past. Read only. */
export function MemoryCard() {
  const m = useLoad(agents.memory).data
  if (!m) return null
  return (
    <Card className="mb-5" title={<><Bot size={14} /> {tr('Shared AI memory')}</>}>
      <p className="mb-2 text-[12.5px] text-slate-600">{m.incidents.length} incidents and {m.agent_notes.length} agent summaries are given to the AI agents.</p>
      <ul className="max-h-60 divide-y divide-slate-100 overflow-y-auto">
        {m.incidents.map((i) => (
          <li key={i.ref} className="py-1.5 text-[12.5px]">
            <b className="font-semibold text-ink">{i.ref}</b> {memoryText(i.title)}
            <span className="text-slate-400"> ({i.site ?? 'no site'}, {i.status.replace('_', ' ')})</span>
            {i.resolution && <span className="block text-slate-500">Resolution: {memoryText(i.resolution)}</span>}
          </li>
        ))}
        {m.agent_notes.map((n) => (
          <li key={n.agent} className="py-1.5 text-[12.5px] text-slate-600"><b className="font-semibold text-ink">{n.agent.replace('_', ' ')}</b> ({n.at}): {n.summary}</li>
        ))}
      </ul>
    </Card>
  )
}

const TRUST = {
  silent: ['Not reporting', 'bg-red-50 text-red-700 ring-red-200'],
  unreliable: ['Do not rely', 'bg-red-50 text-red-700 ring-red-200'],
  doubtful: ['Check first', 'bg-amber-50 text-amber-700 ring-amber-200'],
  not_checked: ['Not checked', 'bg-slate-100 text-slate-600 ring-slate-200'],
  trusted: ['Trusted', 'bg-emerald-50 text-emerald-700 ring-emerald-200'],
} as const

const KIND: Record<TriageGroup['kind'], [string, string]> = {
  sensor_fault: ['Sensor fault', 'bg-amber-50 text-amber-700 ring-amber-200'],
  communication: ['Communication', 'bg-sky-50 text-sky-700 ring-sky-200'],
  power: ['Power', 'bg-orange-50 text-orange-700 ring-orange-200'],
  real_process: ['Real problem', 'bg-red-50 text-red-700 ring-red-200'],
  configuration: ['Configuration', 'bg-violet-50 text-violet-700 ring-violet-200'],
  unknown: ['Unclear', 'bg-slate-100 text-slate-600 ring-slate-200'],
}

/** Data quality agent: device trust from fixed rules (no AI key needed), plus one AI analysis of the open issues. */
export function DataQualityCard({ refreshKey }: { refreshKey: number }) {
  const { can } = useAuth()
  const trust = useLoad(agents.dataQuality, refreshKey) // resolving or assigning an issue changes the states
  const ai = useAgentRun<Triage>(agents.triage, agents.newTriage)
  const [view, setView] = useState<'devices' | 'causes'>('devices')
  // the cause opened from a device link; an object, so clicking the same link again restarts the highlight
  const [focus, setFocus] = useState<{ n: number } | null>(null)
  useEffect(() => {
    if (!focus) return
    document.getElementById(`cause-${focus.n}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    const timer = setTimeout(() => setFocus(null), 4000)
    return () => clearTimeout(timer)
  }, [focus])
  const d = trust.data
  const t = ai.data
  const trusted = d?.devices.filter((x) => x.state === 'trusted').length ?? 0
  const byCode = new Map(d?.devices.map((x) => [x.code, x]))
  const [showTrusted, setShowTrusted] = useState(false)
  const attention = d?.devices.filter((x) => x.state !== 'trusted') ?? []
  const healthy = d?.devices.filter((x) => x.state === 'trusted') ?? []
  const causesOf = (code: string) => t?.groups.flatMap((g, n) => (g.devices?.includes(code) ? [{ n: n + 1, title: g.title }] : [])) ?? []
  const openCause = (n: number) => { setView('causes'); setFocus({ n }) }
  return (
    <Card className="mb-6" title={<><Bot size={14} /> {tr('Data quality agent')}</>}
      action={ai.enabled && can('quality.acknowledge') ? <RunButton busy={ai.busy} has={!!t} onClick={ai.run} label="Analyse with AI" /> : null}>
      {trust.error && <Notice kind="error">{trust.error}</Notice>}
      {ai.err && <Notice kind="error">{ai.err}</Notice>}
      {d && (
        <>
          <dl className="mb-4 grid grid-cols-3 gap-3">
            {([['Total devices', d.devices.length, 'text-ink', 'bg-slate-50'], ['Trusted', trusted, 'text-emerald-700', 'bg-emerald-50/60'], ['Untrusted', attention.length, attention.length ? 'text-amber-700' : 'text-ink', attention.length ? 'bg-amber-50/70' : 'bg-slate-50']] as const).map(([label, n, text, bg]) => (
              <div key={label} className={`rounded-lg px-3 py-2.5 ${bg}`}>
                <dt className="text-[11.5px] text-slate-500">{label}</dt>
                <dd className={`text-2xl font-semibold tabular-nums ${text}`}>{n}</dd>
              </div>
            ))}
          </dl>
          <div className="mb-3 flex flex-wrap items-end gap-x-5 border-b border-slate-200">
            {([['devices', 'Devices'], ['causes', t ? `Root causes (${t.groups.length})` : 'Root causes']] as const).map(([key, label]) => (
              <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key)}
                className={`-mb-px border-b-2 pb-2 text-[13px] font-semibold ${view === key ? 'border-water-600 text-water-700' : 'border-transparent text-slate-500 hover:text-slate-700'}`}>{label}</button>
            ))}
            {d.checked_up_to && <span className="ml-auto pb-2 text-[11px] text-slate-400">Checked up to {d.checked_up_to}</span>}
          </div>
        </>
      )}
      {d && view === 'devices' && (
        <div className="max-h-[32rem] overflow-y-auto pr-1">
          {attention.length ? (
            <>
              <h4 className="mb-2 text-[12.5px] font-semibold text-ink">Needs attention ({attention.length})</h4>
              <ul className="space-y-2.5">
                {attention.map((x) => <DeviceProblem key={x.code} x={x} causes={causesOf(x.code)} onCause={openCause} />)}
              </ul>
            </>
          ) : <p className="text-[12.5px] text-slate-500">No device needs attention.</p>}
          {!!healthy.length && (
            <div className="mt-4">
              <button type="button" aria-expanded={showTrusted} onClick={() => setShowTrusted(!showTrusted)}
                className="flex items-center gap-1.5 text-[12.5px] font-semibold text-slate-600 hover:text-ink">
                <ChevronDown size={14} className={showTrusted ? '' : '-rotate-90'} /> Trusted devices ({healthy.length})
              </button>
              {showTrusted && (
                <ul className="mt-2 divide-y divide-slate-100 rounded-lg border border-slate-200">
                  {healthy.map((x) => (
                    <li key={x.code} className="px-3 py-2 text-[12.5px]">
                      <div className="flex flex-wrap items-center justify-between gap-2" title={x.detail || undefined}>
                        <span className="text-ink">{deviceName(x.name)}</span>
                        <span className="text-[11.5px] text-slate-400">
                          {x.completeness === null ? 'Completeness unknown' : `${x.completeness}% complete`}{x.open ? `, ${x.open} minor open` : ''}
                        </span>
                      </div>
                      <CauseLinks causes={causesOf(x.code)} onCause={openCause} />
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}
      {view === 'causes' && (t ? (
        <>
          {t.summary && <p className="mb-3 max-w-3xl text-[13px] leading-relaxed text-slate-700">{t.summary}</p>}
          <div className="grid items-start gap-3 lg:grid-cols-2">
            {t.groups.map((g, n) => <Group key={`${t.run_id}-${n}`} until={t.created_at} n={n + 1} g={g} highlighted={focus?.n === n + 1} devices={(g.devices ?? []).flatMap((c) => byCode.get(c) ?? [])} />)}
          </div>
          <CheckBadge check={t.check} />
          <Meta r={t}>Suggestions only: resolve or assign issues in the list below.{' '}</Meta>
        </>
      ) : (
        <p className="text-[12.5px] text-slate-500">
          {ai.enabled ? 'No AI analysis yet. Run it to see the root cause, evidence and recommended action for each problem.'
            : 'AI analysis is not set up. Device trust comes from fixed rules and works without it.'}
        </p>
      ))}
    </Card>
  )
}

/** "Site: Device" without saying the site twice. */
function deviceName(name: string): string {
  const [site, ...rest] = name.split(': ')
  const device = rest.join(': ')
  return device.startsWith(site) ? device : name
}

type CauseRef = { n: number; title: string }

function CauseLinks({ causes, onCause }: { causes: CauseRef[]; onCause: (n: number) => void }) {
  if (!causes.length) return null
  return (
    <ul className="mt-1 space-y-1">
      {causes.map((c) => (
        <li key={c.n}>
          <button type="button" onClick={() => onCause(c.n)} className="text-left text-[12px] font-medium text-water-700 hover:underline">Cause {c.n}: {c.title}</button>
        </li>
      ))}
    </ul>
  )
}

function AgentTags({ names }: { names: string[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {names.map((a) => <span key={a} className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">{a}</span>)}
    </div>
  )
}

function Section({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <p className="mb-1 text-[11px] font-semibold text-slate-400">{label}</p>
      {children}
    </div>
  )
}

function DeviceProblem({ x, causes, onCause }: { x: DataTrust; causes: CauseRef[]; onCause: (n: number) => void }) {
  const [label, cls] = TRUST[x.state]
  // "Flatline (P1, P2); Calibration unknown (...)": one line per problem. Completeness has its own bar above.
  const problems = x.detail.split('; ').filter((p) => p && !p.startsWith('lowest signal completeness'))
    .map((p) => /^(.*?)(?: \((.*)\))?$/.exec(p) ?? [p, p, ''])
  return (
    <li className="rounded-lg border border-slate-200 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <b className="text-[13px] font-semibold text-ink">{deviceName(x.name)}</b>
        <span className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>{label}</span>
        <span className="ml-auto flex items-center gap-2 text-[11.5px] text-slate-500">
          {x.completeness === null ? 'Completeness unknown' : (
            <>
              <span className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-100" aria-hidden>
                <span className={`block h-full ${x.completeness < 95 ? 'bg-amber-500' : 'bg-emerald-500'}`} style={{ width: `${Math.min(x.completeness, 100)}%` }} />
              </span>
              {x.completeness}% complete
            </>
          )}
        </span>
      </div>
      <div className="mt-2.5 grid gap-3 sm:grid-cols-[1.4fr_1fr]">
        <Section label={`Open issues (${x.open})`}>
          {problems.length ? (
            <ul className="space-y-0.5 text-[12px]">
              {problems.map(([full, name, signals]) => (
                <li key={full} className="break-words text-slate-700">{name}{signals && <span className="ml-1.5 text-[11px] text-slate-400">{signals}</span>}</li>
              ))}
            </ul>
          ) : <p className="text-[12px] text-slate-500">None recorded</p>}
        </Section>
        {!!x.affects.length && <Section label="Affected agents"><AgentTags names={x.affects} /></Section>}
      </div>
      {!!causes.length && <div className="mt-2.5 border-t border-slate-100 pt-2"><Section label="Root causes"><CauseLinks causes={causes} onCause={onCause} /></Section></div>}
    </li>
  )
}

const CONFIDENCE: Record<string, string> = {
  high: 'text-emerald-700 ring-emerald-200', medium: 'text-amber-700 ring-amber-200', low: 'text-slate-500 ring-slate-200',
}

function Group({ n, g, devices, highlighted, until }: { n: number; g: TriageGroup; devices: DataTrust[]; highlighted: boolean; until?: string }) {
  const [open, setOpen] = useState(false)
  const [label, cls] = KIND[g.kind]
  const affects = [...new Set(devices.flatMap((x) => x.affects))]
  return (
    <article id={`cause-${n}`} className={`space-y-3 rounded-lg border p-3.5 transition-colors duration-500 ${highlighted ? 'border-blue-500 bg-blue-50 ring-1 ring-blue-500' : g.water_quality_risk ? 'border-red-200 bg-red-50/40' : 'border-slate-200'}`}>
      <header>
        <h4 className="text-[13.5px] font-semibold text-ink">{n}. {g.title}</h4>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10.5px] font-semibold">
          <span className="rounded-full px-2 py-0.5 text-violet-700 ring-1 ring-violet-200">AI-suspected, not confirmed</span>
          <span className={`rounded-full px-2 py-0.5 ring-1 ${cls}`}>{label}</span>
          <span className={`rounded-full px-2 py-0.5 ring-1 ${CONFIDENCE[g.confidence?.toLowerCase()] ?? CONFIDENCE.low}`}>{g.confidence} confidence</span>
          {g.water_quality_risk && <span className="flex items-center gap-1 text-red-700"><ShieldAlert size={12} />Check water quality manually</span>}
        </div>
      </header>
      <p className="text-[11px] text-slate-500">Confidence is the AI's own rating, based on {g.evidence.length} cited item{g.evidence.length === 1 ? '' : 's'}{g.evidence.length ? '' : ': treat it as unsupported'}. Open the readings below to check it.</p>
      {g.root_cause && <Section label="Root cause"><p className={`text-[12.5px] text-slate-700 ${open ? '' : 'line-clamp-3'}`}>{g.root_cause}</p></Section>}
      {g.action && (
        <div className="rounded-md border-l-2 border-water-600 bg-slate-50 px-2.5 py-2">
          <Section label="Recommended action"><p className={`text-[12.5px] text-ink ${open ? '' : 'line-clamp-3'}`}>{g.action}</p></Section>
        </div>
      )}
      <AiEvidence devices={g.devices ?? []} until={until} />
      {!g.action && <p className="text-[12px] text-slate-600">No action was suggested: inspect the listed devices and confirm the readings on site.</p>}
      {!!devices.length && <Section label="Devices"><p className="text-[12px] text-slate-600">{devices.map((x) => deviceName(x.name)).join(', ')}</p></Section>}
      {!!affects.length && <Section label="Affected agents"><AgentTags names={affects} /></Section>}
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex items-center gap-1 text-[11.5px] font-semibold text-slate-500 hover:text-ink">
        <ChevronDown size={13} className={open ? 'rotate-180' : ''} /> {open ? 'Hide details' : `Evidence and issues (${g.issues.length})`}
      </button>
      {open && (
        <div className="space-y-2.5 text-[11.5px] text-slate-600">
          {!!g.evidence.length && <Section label="Evidence"><ul className="list-disc space-y-0.5 pl-4">{g.evidence.map((e, k) => <li key={k}>{e}</li>)}</ul></Section>}
          {!!g.issues.length && <Section label="Issues covered"><ul className="space-y-0.5">{g.issues.map((e, k) => <li key={k} className="break-words">{e}</li>)}</ul></Section>}
        </div>
      )}
    </article>
  )
}
