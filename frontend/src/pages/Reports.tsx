import { SpareReports } from '../components/SpareParts'
import {
  ArrowLeft, BarChart3, CalendarDays, ChevronLeft, ChevronRight, Download, FileSpreadsheet, FileText, Landmark, Lock,
  Printer, Search, Sheet, Waves, Droplets, Info, Wrench, Map as MapIcon, BrainCircuit, ShieldCheck,
} from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import {
  reportLibrary, type LibraryCategory, type LibraryReport, type ReportCell, type ReportChart, type ReportFormat,
  type ReportLibrary, type ReportQuery, type ReportResult, type ReportTable,
} from '../api'
import { FreezeButton, LineagePanel, Snapshots } from '../components/Lineage'
import { ComplianceIntelligence } from '../components/ComplianceIntelligence'
import { ChartSkeleton, Loading, Notice, PageHeader } from '../components/ui'
import { useLoad } from '../hooks'
import { tr, useT } from '../i18n'

// ================================================================================================ helpers

const PALETTE = ['#2563eb', '#0d9488', '#ea580c', '#9333ea', '#db2777', '#65a30d', '#0e7490', '#ca8a04', '#4f46e5', '#dc2626']
const CATEGORY_ICON: Record<number, ReactNode> = {
  1: <Landmark size={18} />, 2: <Droplets size={18} />, 3: <Waves size={18} />,
  12: <Wrench size={18} />, 13: <MapIcon size={18} />, 14: <BrainCircuit size={18} />, 15: <ShieldCheck size={18} />,
}
const PERIOD_LABEL: Record<LibraryReport['period'], string> = { range: 'Date range', day: 'One day', hourly: 'Hourly', monthly: 'Monthly' }
const MAX_DAYS: Record<LibraryReport['period'], number> = { range: 92, day: 1, hourly: 7, monthly: 366 }
const STATUS: Record<LibraryReport['status'], { label: string; cls: string }> = {
  ready: { label: 'Ready', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20' },
  partial: { label: 'Partly needs inputs', cls: 'bg-amber-50 text-amber-700 ring-amber-600/20' },
  needs_data: { label: 'Needs field data', cls: 'bg-slate-100 text-slate-600 ring-slate-500/20' },
}

function fmt(v: ReportCell | undefined): string {
  if (v === null || v === undefined) return '–'
  if (typeof v === 'string') return v
  if (v === 0) return '0'
  const a = Math.abs(v)
  const digits = Number.isInteger(v) ? 0 : a >= 1000 ? 0 : a >= 10 ? 1 : 2
  return v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

const iso = (d: Date) => d.toISOString().slice(0, 10)
const todayIst = () => iso(new Date(Date.now() + 330 * 60_000))
const parse = (s: string) => new Date(`${s}T00:00:00Z`)
const addDays = (s: string, n: number) => { const d = parse(s); d.setUTCDate(d.getUTCDate() + n); return iso(d) }
const daysBetween = (a: string, b: string) => Math.round((parse(b).getTime() - parse(a).getTime()) / 86_400_000) + 1
const monthStart = (s: string) => `${s.slice(0, 7)}-01`
const monthEnd = (ym: string) => { const d = parse(`${ym}-01`); d.setUTCMonth(d.getUTCMonth() + 1); d.setUTCDate(0); return iso(d) }
const addMonths = (s: string, n: number) => { const d = parse(monthStart(s)); d.setUTCMonth(d.getUTCMonth() + n); return iso(d) }
const nice = (s: string) => parse(s).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })

function toneFor(text: string): string {
  const t = text.toLowerCase()
  if (/(non-functional|fault|not met|short|loss|escalate|overdue|below|unverified|critical|suspected|no data|stale)/.test(t)) return 'text-red-600'
  if (/(partial|not recorded|not set|check|missing|pending|no |demonstration|measured zero|high|provisional|zero recorded)/.test(t)) return 'text-amber-600'
  if (/(functional|met|within|verified|sufficient|on schedule|meets|in hand|valid readings|complete)/.test(t)) return 'text-emerald-600'
  return ''
}

/** Default period for a report: the last days that have data. */
function defaultPeriod(r: LibraryReport, lastDay: string): { start: string; end: string } {
  if (r.period === 'day' || r.period === 'hourly') return { start: lastDay, end: lastDay }
  if (r.period === 'monthly') return { start: addMonths(lastDay, -2), end: lastDay }
  return { start: addDays(lastDay, -6), end: lastDay }
}

// ================================================================================================ page

export function Reports() {
  useT()
  const lib = useLoad(() => reportLibrary.list(), 'library')
  const [params, setParams] = useSearchParams()
  const open = params.get('r')

  if (lib.loading && !lib.data) return <Loading label="Loading reports…" />
  if (lib.error) return <Notice kind="error">{lib.error}</Notice>
  const data = lib.data!
  const report = data.categories.flatMap((c) => c.reports).find((r) => r.id === open)

  if (report) {
    return <ReportView key={report.id} lib={data} report={report} onBack={() => setParams((p) => { p.delete('r'); return p })} />
  }
  const view = params.get('view') === 'compliance' ? 'compliance' : 'library'
  const tabs = (
    <div className="mb-5 inline-flex gap-1 rounded-xl bg-slate-50 p-1 ring-1 ring-slate-200">
      {([['library', 'Report library'], ['compliance', 'Compliance']] as const).filter(([k]) => !HIDDEN_TABS.includes(k)).map(([k, label]) => (
        <button key={k} type="button" aria-pressed={view === k} onClick={() => setParams(k === 'library' ? {} : { view: k })}
          className={`rounded-lg px-4 py-2 text-sm font-medium transition ${view === k ? 'bg-water-400 text-navy shadow-sm' : 'text-slate-500 hover:bg-white'}`}>
          {tr(label)}
        </button>
      ))}
    </div>
  )
  if (view === 'compliance') {
    return (
      <>
        <PageHeader title="Reports" subtitle="What meets the standard, what does not, and what still needs evidence." />
        {tabs}
        <ComplianceIntelligence />
      </>
    )
  }
  return (
    <>
      {tabs}
      <LibraryView lib={data} cat={Number(params.get('c')) || 1}
        onCat={(c) => setParams({ c: String(c) })} onOpen={(r) => setParams({ c: String(r.category), r: r.id })} />
      <Snapshots />
    </>
  )
}

// ================================================================================================ library

function LibraryView({ lib, cat, onCat, onOpen }: { lib: ReportLibrary; cat: number; onCat: (c: number) => void; onOpen: (r: LibraryReport) => void }) {
  const [q, setQ] = useState('')
  const all = lib.categories.flatMap((c) => c.reports)
  const term = q.trim().toLowerCase()
  const found = term ? all.filter((r) => `${r.id} ${r.name} ${r.purpose}`.toLowerCase().includes(term)) : null
  const current = lib.categories.find((c) => c.no === cat) ?? lib.categories[0]
  const ready = lib.categories.filter((c) => c.status === 'available').length

  return (
    <div className="animate-fade-up">
      <PageHeader title="Reports" subtitle="Master Reports Module: predefined government and operations reports, ready to download as PDF, Excel or CSV.">
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="rounded-full bg-water-600 px-3 py-1 font-semibold text-white">{lib.implemented} / {lib.total} {tr('reports available')}</span>
          <span className="rounded-full bg-white px-3 py-1 font-medium text-slate-600 ring-1 ring-slate-200">{ready} / {lib.categories.length} {tr('categories')}</span>
          {lib.range.last_day && <span className="rounded-full bg-white px-3 py-1 font-medium text-slate-600 ring-1 ring-slate-200">{tr('Data up to')} {nice(lib.range.last_day)}</span>}
        </div>
      </PageHeader>
      <div className="mb-4"><SpareReports /></div>

      <div className="grid gap-6 lg:grid-cols-[290px_1fr]">
        <nav className="h-fit overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm lg:sticky lg:top-20">
          <div className="border-b border-slate-200 bg-slate-50/70 px-4 py-2.5 text-[12px] font-semibold uppercase tracking-wider text-slate-500">{tr('Report categories')}</div>
          <ul className="max-h-[70vh] overflow-y-auto py-1">
            {lib.categories.map((c) => {
              const active = !found && c.no === current.no
              const planned = c.status === 'planned'
              return (
                <li key={c.no}>
                  <button type="button" onClick={() => { setQ(''); onCat(c.no) }}
                    className={`flex w-full items-center gap-3 px-4 py-2 text-left text-sm transition ${active ? 'bg-water-50 font-semibold text-water-700' : 'text-slate-700 hover:bg-slate-50'} ${planned ? 'opacity-60' : ''}`}>
                    <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-md text-[11px] font-bold ${active ? 'bg-water-600 text-white' : 'bg-slate-100 text-slate-500'}`}>{c.no}</span>
                    <span className="min-w-0 flex-1 leading-tight">{tr(c.name.replace(/ Reports$/, ''))}</span>
                    {planned ? <Lock size={13} className="shrink-0 text-slate-400" /> : <span className="shrink-0 rounded-full bg-emerald-50 px-1.5 text-[10px] font-semibold text-emerald-700">{c.reports.length}</span>}
                  </button>
                </li>
              )
            })}
          </ul>
        </nav>

        <div className="min-w-0 space-y-4">
          <label className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-sm focus-within:ring-2 focus-within:ring-water-200">
            <Search size={16} className="text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search reports, e.g. LPCD, chlorine, intake…')}
              className="w-full bg-transparent text-sm outline-none placeholder:text-slate-400" />
          </label>

          {found ? (
            <>
              <p className="text-sm text-slate-500">{found.length} {tr('reports match')} “{q}”</p>
              <ReportGrid reports={found} onOpen={onOpen} />
            </>
          ) : (
            <CategoryPanel cat={current} onOpen={onOpen} />
          )}
        </div>
      </div>
    </div>
  )
}

function CategoryPanel({ cat, onOpen }: { cat: LibraryCategory; onOpen: (r: LibraryReport) => void }) {
  return (
    <div key={cat.no} className="animate-fade-up space-y-4">
      <div className="flex items-center gap-3 rounded-lg bg-gradient-to-r from-navy to-water-600 px-5 py-4 text-white shadow-sm">
        <span className="grid h-10 w-10 place-items-center rounded-lg bg-white/15">{CATEGORY_ICON[cat.no] ?? <BarChart3 size={18} />}</span>
        <div className="min-w-0 flex-1">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-water-200">{tr('Category')} {cat.no}</div>
          <h2 className="text-lg font-semibold leading-tight">{tr(cat.name)}</h2>
        </div>
        <span className="rounded-full bg-white/15 px-3 py-1 text-xs font-semibold">{cat.status === 'available' ? `${cat.reports.length} ${tr('reports')}` : `${cat.count} ${tr('planned')}`}</span>
      </div>
      {cat.status === 'planned' ? (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
          <Lock className="mx-auto text-slate-300" size={28} />
          <p className="mt-3 font-medium text-slate-700">{tr('Planned for a later phase')}</p>
          <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
            {cat.count} {tr('reports in this category are listed in the Master Reports Module and will be built on the same reporting engine.')}
          </p>
        </div>
      ) : (
        <ReportGrid reports={cat.reports} onOpen={onOpen} />
      )}
    </div>
  )
}

function ReportGrid({ reports, onOpen }: { reports: LibraryReport[]; onOpen: (r: LibraryReport) => void }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-3">
      {reports.map((r, i) => (
        <button key={r.id} type="button" onClick={() => onOpen(r)} style={{ animationDelay: `${i * 35}ms` }}
          className="animate-fade-up group flex flex-col rounded-lg border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:-translate-y-0.5 hover:border-water-400 hover:shadow-md">
          <div className="flex items-center justify-between gap-2">
            <span className="rounded bg-navy px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">{r.id}</span>
            <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${STATUS[r.status].cls}`}>{tr(STATUS[r.status].label)}</span>
          </div>
          <h3 className="mt-2.5 font-semibold leading-snug text-slate-800 group-hover:text-water-700">{r.name}</h3>
          <p className="mt-1 flex-1 text-[13px] leading-snug text-slate-500">{r.purpose}</p>
          <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2.5 text-xs text-slate-500">
            <span className="flex items-center gap-1.5"><CalendarDays size={13} />{tr(PERIOD_LABEL[r.period])}{r.site_filter ? ` · ${tr('by village')}` : ''}</span>
            <span className="flex items-center gap-1 font-semibold text-water-600">{tr('Open')} <ChevronRight size={14} className="transition group-hover:translate-x-0.5" /></span>
          </div>
        </button>
      ))}
    </div>
  )
}

// ================================================================================================ one report

function ReportView({ lib, report, onBack }: { lib: ReportLibrary; report: LibraryReport; onBack: () => void }) {
  // work records (alerts, incidents, audit) run up to today; telemetry reports up to the last reading
  const [lastDay] = useState(() => (report.clock === 'now' ? todayIst() : lib.range.last_day ?? todayIst()))
  const firstDay = lib.range.first_day ?? addDays(lastDay, -365)
  const [period, setPeriod] = useState(() => defaultPeriod(report, lastDay))
  const [site, setSite] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [trace, setTrace] = useState<string | null>(null)   // the clicked row, '' = the whole report

  const span = daysBetween(period.start, period.end)
  const invalid = period.end < period.start ? 'The end date is before the start date.'
    : span > MAX_DAYS[report.period] ? `Choose at most ${MAX_DAYS[report.period]} days for this report.` : null
  const query: ReportQuery = useMemo(() => ({ start: period.start, end: period.end, site: site || undefined }),
    [period, site])
  const result = useLoad(() => (invalid ? Promise.reject(new Error(invalid)) : reportLibrary.preview(report.id, query)),
    JSON.stringify([report.id, query, invalid]))

  const run = async (what: ReportFormat | 'print') => {
    setBusy(what)
    setFailed(null)
    try {
      if (what === 'print') await reportLibrary.print(report.id, query)
      else await reportLibrary.download(report.id, what, query)
    } catch (e) {
      setFailed((e as Error).message)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="animate-fade-up space-y-5">
      <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-sm font-medium text-water-600 hover:text-water-700">
        <ArrowLeft size={15} /> {tr('All reports')}
      </button>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded bg-navy px-1.5 py-0.5 font-mono font-bold text-white">{report.id}</span>
            <span className="text-slate-500">{tr('Category')} {report.category}</span>
            <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${STATUS[report.status].cls}`}>{tr(STATUS[report.status].label)}</span>
          </div>
          <h1 className="mt-1.5 text-xl font-semibold tracking-tight text-slate-900">{report.name}</h1>
          <p className="mt-0.5 text-sm text-slate-500">{report.purpose}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <ExportButton icon={<FileText size={16} />} label="PDF" primary busy={busy === 'pdf'} disabled={!!invalid || !!busy} onClick={() => run('pdf')} />
          <ExportButton icon={<FileSpreadsheet size={16} />} label="Excel" busy={busy === 'xlsx'} disabled={!!invalid || !!busy} onClick={() => run('xlsx')} />
          <ExportButton icon={<Sheet size={16} />} label="CSV" busy={busy === 'csv'} disabled={!!invalid || !!busy} onClick={() => run('csv')} />
          <ExportButton icon={<Printer size={16} />} label="Print" busy={busy === 'print'} disabled={!!invalid || !!busy} onClick={() => run('print')} />
          <ExportButton icon={<Info size={16} />} label={tr('Sources')} busy={false} disabled={!!invalid} onClick={() => setTrace('')} />
          <FreezeButton key={JSON.stringify(query)} reportId={report.id} query={query} disabled={!!invalid || !!busy} />
        </div>
      </div>

      <Filters report={report} lib={lib} period={period} setPeriod={setPeriod} lastDay={lastDay} firstDay={firstDay}
        site={site} setSite={setSite} />

      {failed && <Notice kind="error">{failed}</Notice>}
      {invalid && <Notice kind="warn">{tr(invalid)}</Notice>}
      {!invalid && result.error && <Notice kind="error">{result.error}</Notice>}
      {!invalid && !result.data && result.loading && <PreviewSkeleton />}
      {!invalid && result.data && (
        <div className={result.loading ? 'loading-dim' : ''}>
          {trace !== null && <div className="mb-5"><LineagePanel key={trace} reportId={report.id} query={query} period={period} focus={trace} onClose={() => setTrace(null)} /></div>}
          <Preview r={result.data} onTrace={(row) => { setTrace(row); window.scrollTo({ top: 0, behavior: 'smooth' }) }} />
        </div>
      )}
    </div>
  )
}

function ExportButton({ icon, label, onClick, busy, disabled, primary = false }: { icon: ReactNode; label: string; onClick: () => void; busy: boolean; disabled: boolean; primary?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled}
      className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold shadow-sm transition disabled:cursor-not-allowed disabled:opacity-50 ${primary ? 'bg-water-600 text-white hover:bg-water-700' : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50'}`}>
      {busy ? <span className={`h-4 w-4 animate-spin rounded-full border-2 ${primary ? 'border-white/40 border-t-white' : 'border-slate-200 border-t-water-600'}`} /> : icon}
      {label === 'Print' ? tr('Print') : label}
      {['PDF', 'Excel', 'CSV'].includes(label) && !busy && <Download size={13} className="opacity-60" />}
    </button>
  )
}

type Period = { start: string; end: string }

function Filters({ report, lib, period, setPeriod, lastDay, firstDay, site, setSite }: {
  report: LibraryReport; lib: ReportLibrary; period: Period; setPeriod: (p: Period) => void; lastDay: string; firstDay: string
  site: string; setSite: (s: string) => void
}) {
  const presets: { label: string; p: Period }[] =
    report.period === 'day' ? [
      { label: 'Latest day', p: { start: lastDay, end: lastDay } },
      { label: 'Day before', p: { start: addDays(lastDay, -1), end: addDays(lastDay, -1) } },
    ] : report.period === 'hourly' ? [
      { label: 'Latest day', p: { start: lastDay, end: lastDay } },
      { label: 'Last 3 days', p: { start: addDays(lastDay, -2), end: lastDay } },
      { label: 'Last 7 days', p: { start: addDays(lastDay, -6), end: lastDay } },
    ] : report.period === 'monthly' ? [
      { label: 'This month', p: { start: monthStart(lastDay), end: lastDay } },
      { label: 'Last 3 months', p: { start: addMonths(lastDay, -2), end: lastDay } },
      { label: 'Last 6 months', p: { start: addMonths(lastDay, -5), end: lastDay } },
    ] : [
      { label: 'Latest day', p: { start: lastDay, end: lastDay } },
      { label: 'Last 7 days', p: { start: addDays(lastDay, -6), end: lastDay } },
      { label: 'Last 30 days', p: { start: addDays(lastDay, -29), end: lastDay } },
      { label: 'This month', p: { start: monthStart(lastDay), end: lastDay } },
      { label: 'Last month', p: { start: addMonths(lastDay, -1), end: addDays(monthStart(lastDay), -1) } },
    ]
  const input = 'rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-700 outline-none focus:border-water-400 focus:ring-2 focus:ring-water-100'
  const shift = (n: number) => setPeriod({ start: addDays(period.start, n), end: addDays(period.end, n) })

  return (
    <div className="flex flex-wrap items-end gap-x-6 gap-y-4 rounded-lg border border-slate-200 bg-white px-5 py-4 shadow-sm">
      <div>
        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{tr('Period')}</div>
        <div className="flex flex-wrap gap-1.5">
          {presets.map((x) => {
            const on = x.p.start === period.start && x.p.end === period.end
            return (
              <button key={x.label} type="button" onClick={() => setPeriod(x.p)}
                className={`rounded-full px-3 py-1 text-xs font-semibold transition ${on ? 'bg-water-600 text-white shadow-sm' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
                {tr(x.label)}
              </button>
            )
          })}
        </div>
      </div>

      <div>
        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{report.period === 'day' ? tr('Day') : tr('From – to')}</div>
        {report.period === 'day' ? (
          <div className="flex items-center gap-1">
            <button type="button" aria-label={tr('Previous day')} onClick={() => shift(-1)} className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100"><ChevronLeft size={16} /></button>
            <input type="date" className={input} value={period.end} min={firstDay} max={lastDay}
              onChange={(e) => e.target.value && setPeriod({ start: e.target.value, end: e.target.value })} />
            <button type="button" aria-label={tr('Next day')} onClick={() => shift(1)} disabled={period.end >= lastDay} className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 disabled:opacity-30"><ChevronRight size={16} /></button>
          </div>
        ) : report.period === 'monthly' ? (
          <div className="flex items-center gap-2">
            <input type="month" className={input} value={period.start.slice(0, 7)} max={lastDay.slice(0, 7)}
              onChange={(e) => e.target.value && setPeriod({ ...period, start: `${e.target.value}-01` })} />
            <span className="text-slate-400">–</span>
            <input type="month" className={input} value={period.end.slice(0, 7)} max={lastDay.slice(0, 7)}
              onChange={(e) => e.target.value && setPeriod({ ...period, end: e.target.value >= lastDay.slice(0, 7) ? lastDay : monthEnd(e.target.value) })} />
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <input type="date" className={input} value={period.start} min={firstDay} max={lastDay}
              onChange={(e) => e.target.value && setPeriod({ ...period, start: e.target.value })} />
            <span className="text-slate-400">–</span>
            <input type="date" className={input} value={period.end} min={firstDay} max={lastDay}
              onChange={(e) => e.target.value && setPeriod({ ...period, end: e.target.value })} />
          </div>
        )}
      </div>

      {report.site_filter && (
        <div>
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{tr('Village / supply point')}</div>
          <select className={`${input} min-w-[220px]`} value={site} onChange={(e) => setSite(e.target.value)}>
            <option value="">{tr('All supply points')}</option>
            {lib.supply_points.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
          </select>
        </div>
      )}
    </div>
  )
}

// ================================================================================================ preview

function PreviewSkeleton() {
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-[92px] rounded-lg" style={{ animationDelay: `${i * 100}ms` }} />)}
      </div>
      <div className="rounded-lg border border-slate-200 bg-white p-5"><ChartSkeleton height={280} /></div>
      <div className="rounded-lg border border-slate-200 bg-white"><Loading label="Preparing report…" /></div>
    </div>
  )
}

const KPI_TONE: Record<string, { bar: string; text: string }> = {
  good: { bar: 'bg-emerald-500', text: 'text-emerald-700' },
  warn: { bar: 'bg-amber-500', text: 'text-amber-700' },
  bad: { bar: 'bg-red-500', text: 'text-red-700' },
  neutral: { bar: 'bg-water-400', text: 'text-slate-900' },
}

function Preview({ r, onTrace }: { r: ReportResult; onTrace: (row: string) => void }) {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
        <span className="flex items-center gap-1.5"><CalendarDays size={13} /> {r.period.label} (IST)</span>
        {r.site_name && <span>{tr('Site')}: <b className="font-semibold text-slate-700">{r.site_name}</b></span>}
        <span>{r.scheme}</span>
        {r.version && <span>{tr('Report version')} {r.version}</span>}
      </div>
      {r.sample && (
        <Notice kind="warn"><b>{tr('DEMONSTRATION DATA - NOT FOR OFFICIAL USE.')}</b> {tr('This report includes sample readings; do not use these figures for operational or government decisions.')}</Notice>
      )}
      {r.banner && (
        <div className="flex gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm font-medium text-sky-900">
          <Info size={18} className="mt-0.5 shrink-0 text-sky-600" />
          <div>{r.banner}</div>
        </div>
      )}
      {r.status !== 'ready' && r.needs && (
        <div className="flex gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
          <Info size={18} className="mt-0.5 shrink-0 text-water-600" />
          <div><b>{tr('Inputs not yet recorded')}:</b> {r.needs}. {tr("Figures that need them show 'Not recorded'; the report fills in as soon as they are added.")}</div>
        </div>
      )}

      {r.kpis.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
          {r.kpis.map((k, i) => {
            const t = KPI_TONE[k.tone] ?? KPI_TONE.neutral
            return (
              <div key={k.label} style={{ animationDelay: `${i * 50}ms` }} className="animate-fade-up relative overflow-hidden rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-sm">
                <span className={`absolute inset-y-0 left-0 w-1 ${t.bar}`} />
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{k.label}</div>
                <div className={`mt-1 text-2xl font-semibold tabular-nums ${t.text}`}>
                  {fmt(k.value)}{k.unit && k.value !== null && <span className="ml-1 text-sm font-normal text-slate-500">{k.unit}</span>}
                </div>
                {k.hint && <div className="mt-0.5 truncate text-xs text-slate-500" title={k.hint}>{k.hint}</div>}
              </div>
            )
          })}
        </div>
      )}

      {r.chart && r.chart.rows.length > 0 && <ChartCard chart={r.chart} />}

      {r.tables.map((t) => <TableCard key={t.title} t={t} onTrace={onTrace} />)}

      <div className="rounded-lg border border-slate-200 bg-white px-5 py-4 text-sm shadow-sm">
        <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wider text-slate-500">{tr('Notes and verification')}</h3>
        <ul className="space-y-1.5 text-slate-600">
          {r.notes.map((n) => <li key={n} className="flex gap-2"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-water-500" />{n}</li>)}
        </ul>
        <ul className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500">
          {r.sources.map((n) => <li key={n}>{n}</li>)}
          <li>{tr('Generated')} {r.generated_at} · {r.generated_by}</li>
        </ul>
      </div>
    </div>
  )
}

function ChartCard({ chart }: { chart: ReportChart }) {
  const series = chart.series.slice(0, 10)
  const rows = chart.rows
  const longLabels = rows.length > 6 && rows.some((r) => String(r[chart.x] ?? '').length > 10)
  const tick = { fontSize: 11, fill: '#64748b' }
  const tip = (v: unknown) => `${fmt(typeof v === 'number' ? v : null)}${chart.unit ? ` ${chart.unit}` : ''}`

  return (
    <section className="rounded-lg border border-slate-200 bg-white px-5 py-4 shadow-sm">
      <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-700">
        <span className="h-3 w-[3px] rounded bg-water-400" />{chart.title}{chart.unit && chart.type !== 'pie' && <span className="font-normal text-slate-400">({chart.unit})</span>}
      </h3>
      <div className="animate-chart-in" style={{ height: chart.type === 'pie' ? 300 : longLabels ? 340 : 300 }}>
        <ResponsiveContainer width="100%" height="100%">
          {chart.type === 'pie' ? (
            <PieChart>
              <Pie data={rows} dataKey={series[0].key} nameKey={chart.x} innerRadius="52%" outerRadius="82%" paddingAngle={1.5} stroke="#fff">
                {rows.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
              </Pie>
              <Tooltip formatter={tip} />
              <Legend layout="vertical" align="right" verticalAlign="middle" wrapperStyle={{ fontSize: 12 }} />
            </PieChart>
          ) : chart.type === 'line' ? (
            <LineChart data={rows} margin={{ top: 5, right: 16, left: 4, bottom: longLabels ? 40 : 0 }}>
              <CartesianGrid stroke="#eef2f7" vertical={false} />
              <XAxis dataKey={chart.x} tick={tick} interval="preserveStartEnd" minTickGap={12} />
              <YAxis tick={tick} width={64} tickFormatter={(v: number) => fmt(v)} />
              <Tooltip formatter={tip} />
              {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
              {series.map((s, i) => <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} dot={rows.length < 40} connectNulls={false} />)}
            </LineChart>
          ) : (
            <BarChart data={rows} margin={{ top: 5, right: 16, left: 4, bottom: longLabels ? 60 : 0 }}>
              <CartesianGrid stroke="#eef2f7" vertical={false} />
              <XAxis dataKey={chart.x} tick={longLabels ? { ...tick, textAnchor: 'end' } : tick} angle={longLabels ? -30 : 0} interval={longLabels ? 0 : 'preserveStartEnd'} height={longLabels ? 80 : 30} />
              <YAxis tick={tick} width={64} tickFormatter={(v: number) => fmt(v)} />
              <Tooltip formatter={tip} cursor={{ fill: '#f1f5f9' }} />
              {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
              {series.map((s, i) => (
                <Bar key={s.key} dataKey={s.key} name={s.label} fill={PALETTE[i % PALETTE.length]} stackId={chart.type === 'stacked' ? 'a' : undefined}
                  radius={chart.type === 'stacked' ? 0 : [3, 3, 0, 0]} maxBarSize={48} />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </section>
  )
}

const PAGE_ROWS = 100

function TableCard({ t, onTrace }: { t: ReportTable; onTrace: (row: string) => void }) {
  const [all, setAll] = useState(false)
  const rows = all ? t.rows : t.rows.slice(0, PAGE_ROWS)
  const first = t.columns[0]?.key
  return (
    <section className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/70 px-5 py-2.5">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-700"><span className="h-3 w-[3px] rounded bg-water-400" />{t.title}</h3>
        <span className="text-xs text-slate-500">{t.rows.length} {t.rows.length === 1 ? tr('row') : tr('rows')}</span>
      </div>
      {t.rows.length === 0 ? (
        <p className="px-5 py-6 text-sm italic text-slate-500">{t.note ?? tr('No rows for this period.')}</p>
      ) : (
        <>
          <div className="max-h-[560px] overflow-auto">
            <table className="w-full border-collapse text-[13px]">
              <thead className="sticky top-0 z-10">
                <tr className="bg-navy text-left text-[11px] font-semibold uppercase tracking-wide text-white">
                  {t.columns.map((c, i) => (
                    <th key={c.key} className={`whitespace-nowrap px-3 py-2.5 ${c.num ? 'text-right' : ''} ${i === 0 ? 'sticky left-0 bg-navy' : ''}`}>
                      {c.label}{c.unit && <span className="ml-1 font-normal normal-case text-water-200">({c.unit})</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, j) => {
                  const total = r[first] === 'Total'
                  return (
                    <tr key={j} className={`border-b border-slate-100 ${total ? 'bg-water-50 font-semibold' : 'odd:bg-white even:bg-slate-50/60 hover:bg-water-50/50'}`}>
                      {t.columns.map((c, i) => {
                        const v = r[c.key]
                        const tone = !c.num && typeof v === 'string' && ['status', 'verdict', 'action', 'priority'].includes(c.key) ? toneFor(v) : ''
                        return (
                          <td key={c.key} className={`px-3 py-2 ${c.num ? 'text-right tabular-nums' : ''} ${v === null ? 'text-slate-300' : 'text-slate-700'} ${tone && `font-medium ${tone}`} ${i === 0 ? `sticky left-0 font-medium ${total ? 'bg-water-50' : 'bg-inherit'}` : ''}`}>
                            {i === 0 ? <button type="button" title={tr('See the source of this row')} className="text-left hover:text-water-600 hover:underline" onClick={() => onTrace(total ? '' : t.columns.filter((x) => !x.num).map((x) => r[x.key] ?? '').join(' '))}>{fmt(v)}</button> : fmt(v)}
                          </td>
                        )
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {(t.rows.length > PAGE_ROWS || t.note) && (
            <div className="flex items-center justify-between gap-3 border-t border-slate-100 px-5 py-2 text-xs text-slate-500">
              <span className="italic">{t.note}</span>
              {t.rows.length > PAGE_ROWS && (
                <button type="button" onClick={() => setAll(!all)} className="font-semibold text-water-600 hover:text-water-700">
                  {all ? tr('Show fewer') : `${tr('Show all')} ${t.rows.length}`}
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}

// Tabs hidden for now. To show one again, put // in front of its line.
const HIDDEN_TABS: string[] = [
  'compliance',
]
