import { Activity, ArrowDownUp, Droplets, Eye, FlaskConical, Gauge as GaugeIcon, LayoutGrid, LineChart, List, MapPin, Search, Signal, SignalLow, SignalZero, Waves } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, type DeviceListRow, type LatestRow } from '../api'
import { FreshDot, Loading, Notice, PageHeader, SampleChip } from '../components/ui'
import { AnimatedValue, FlowPipe } from '../components/widgets'
import { deviceKind, KIND_LABEL, latestByDevice, mirrantType, type DeviceKind } from '../deviceKinds'
import { fmtNum, formatIST, freshness, outOfRange, timeAgo, useLoad } from '../hooks'

const KIND_ICON: Record<DeviceKind, ReactNode> = {
  station: <Activity size={18} />,
  analyser: <FlaskConical size={18} />,
  flowmeter: <Waves size={18} />,
  level: <Droplets size={18} />,
}

const KIND_TINT: Record<DeviceKind, string> = {
  station: 'from-indigo-500 to-water-600',
  analyser: 'from-teal-500 to-emerald-600',
  flowmeter: 'from-sky-500 to-water-600',
  level: 'from-cyan-500 to-sky-600',
}

const v = (rows: LatestRow[], code: string) => rows.find((r) => r.tag_code === code)

function MiniTank({ row }: { row?: LatestRow }) {
  const max = row?.range_max ?? 5
  const pct = row?.value == null ? 0 : Math.max(0, Math.min(100, (row.value / max) * 100))
  const bad = row ? outOfRange(row.value, row.range_min, row.range_max) : false
  return (
    <div className="flex items-end gap-3">
      <div className="relative h-16 w-11 overflow-hidden rounded-b-lg rounded-t border-2 border-slate-300 bg-slate-50">
        <div className="absolute inset-x-0 bottom-0 transition-[height] duration-1000 ease-out" style={{ height: `${pct}%` }}>
          <svg className="absolute -top-1.5 left-0 h-2 w-[200%] animate-wave" viewBox="0 0 200 12" preserveAspectRatio="none">
            <path d="M0 6 Q12.5 0 25 6 T50 6 T75 6 T100 6 T125 6 T150 6 T175 6 T200 6 V12 H0 Z" fill={bad ? '#f87171' : '#60C1E5'} />
          </svg>
          <div className={`h-full ${bad ? 'bg-red-400' : 'bg-gradient-to-b from-[#60C1E5] to-water-600'}`} />
        </div>
      </div>
      <div>
        <div className={`text-2xl font-semibold ${bad ? 'text-red-600' : ''}`}><AnimatedValue value={row?.value ?? null} unit="m" /></div>
        <div className="text-[11px] text-slate-400">{row?.value == null ? 'no data' : `${Math.round(pct)}% full`}</div>
      </div>
    </div>
  )
}

function DeviceCard({ d, rows, kind, index }: { d: DeviceListRow; rows: LatestRow[]; kind: DeviceKind; index: number }) {
  const f = freshness(d.last_data_at)
  const pumps = rows.filter((r) => /^P\d_STATUS$/.test(r.tag_code) && r.value !== null)
  const running = pumps.filter((p) => p.value).length
  const flows = rows.filter((r) => /^FM\d_FLOW_RATE$/.test(r.tag_code) && r.value !== null)

  return (
    <Link
      to={`/devices/${d.code}`}
      style={{ animationDelay: `${Math.min(index, 12) * 45}ms` }}
      className="group relative flex animate-fade-up flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white p-5 transition duration-300 hover:-translate-y-1 hover:border-water-500/40 hover:shadow-xl hover:shadow-water-500/10"
    >
      <div className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${KIND_TINT[kind]} opacity-70 transition group-hover:opacity-100`} />
      <div className="flex items-start gap-3">
        <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br ${KIND_TINT[kind]} text-white shadow-md transition group-hover:scale-110`}>
          {KIND_ICON[kind]}
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate font-semibold text-ink group-hover:text-water-700">{d.name}</div>
          <div className="truncate font-mono text-[11px] text-slate-400">{d.vendor_device_id ?? 'ID pending'} · {d.site_name}</div>
        </div>
        <span className="flex items-center gap-1.5 rounded-full bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-600 ring-1 ring-slate-200">
          <FreshDot f={f} />
          {f === 'live' ? 'Online' : f === 'delayed' ? 'Delayed' : f === 'offline' ? 'Offline' : 'No data'}
        </span>
      </div>

      <div className="mt-4 min-h-[76px]">
        {d.tags_with_data === 0 ? (
          <div className="flex h-full items-center rounded-xl border border-dashed border-slate-200 px-3 py-4 text-xs text-slate-400">
            No readings yet
          </div>
        ) : kind === 'level' ? (
          <MiniTank row={v(rows, 'LEVEL')} />
        ) : kind === 'flowmeter' ? (
          <div className="space-y-2">
            <FlowPipe value={v(rows, 'FLOW_RATE')?.value ?? null} />
            <div className="flex justify-between text-xs text-slate-500">
              <span>Today</span>
              <span className="font-semibold text-ink"><AnimatedValue value={v(rows, 'DAILY_VOLUME')?.value ?? null} unit="m3" /></span>
            </div>
          </div>
        ) : kind === 'analyser' ? (
          <div className="grid grid-cols-3 gap-2">
            {(['CHLORINE', 'PH', 'TURBIDITY'] as const).map((c) => {
              const r = v(rows, c)
              const bad = r ? outOfRange(r.value, r.range_min, r.range_max) : false
              return (
                <div key={c} className={`rounded-xl p-2 text-center ${bad ? 'bg-red-50' : 'bg-slate-50'}`}>
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{c === 'TURBIDITY' ? 'NTU' : c === 'PH' ? 'pH' : 'Cl₂'}</div>
                  <div className={`text-lg font-semibold ${bad ? 'text-red-600' : ''}`}><AnimatedValue value={r?.value ?? null} /></div>
                </div>
              )
            })}
          </div>
        ) : (
          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-500">Pumps</span>
              <span className="flex items-center gap-1.5">
                {pumps.map((p) => (
                  <span key={p.tag_code} className={`h-3 w-3 rounded-full ${p.value ? 'animate-glow bg-emerald-500' : 'bg-slate-300'}`} title={p.tag_code} />
                ))}
                <b className="ml-1 tabular-nums">{running}/{pumps.length}</b>
              </span>
            </div>
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-500">Sump level</span>
              <b><AnimatedValue value={v(rows, 'SUMP_LEVEL')?.value ?? null} unit="m" /></b>
            </div>
            {flows.length > 0 && (
              <div className="flex items-center justify-between text-sm">
                <span className="text-slate-500">Flow</span>
                <b><AnimatedValue value={flows.reduce((a, r) => a + (r.value ?? 0), 0)} unit="m3/h" /></b>
              </div>
            )}
          </div>
        )}
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-[11px] text-slate-400">
        <span title={formatIST(d.last_data_at)}>{d.last_data_at ? timeAgo(d.last_data_at) : 'never'} · {d.tags_with_data}/{d.tag_count} tags</span>
        {d.open_issues > 0 && <span className="rounded-full bg-amber-50 px-2 py-0.5 font-semibold text-amber-700">{d.open_issues} issues</span>}
      </div>
    </Link>
  )
}

/** The one reading that best describes a device right now. */
function keyReading(kind: DeviceKind, rows: LatestRow[]): { text: string; bad: boolean } {
  const fmt = (r?: LatestRow) => (r && r.value !== null ? fmtNum(r.value, r.unit) : '—')
  const bad = (r?: LatestRow) => !!r && outOfRange(r.value, r.range_min, r.range_max)
  if (kind === 'level') { const r = v(rows, 'LEVEL'); return { text: `Level ${fmt(r)}`, bad: bad(r) } }
  if (kind === 'flowmeter') { const r = v(rows, 'FLOW_RATE'); return { text: `Flow ${fmt(r)}`, bad: bad(r) } }
  if (kind === 'analyser') { const r = v(rows, 'CHLORINE'); return { text: `Cl₂ ${fmt(r)}`, bad: bad(r) } }
  const pumps = rows.filter((r) => /^P\d_STATUS$/.test(r.tag_code) && r.value !== null)
  if (pumps.length) return { text: `Pumps ${pumps.filter((p) => p.value).length}/${pumps.length} running`, bad: false }
  const lvl = v(rows, 'SUMP_LEVEL')
  return { text: lvl ? `Sump ${fmt(lvl)}` : '—', bad: bad(lvl) }
}

function SignalIcon({ f }: { f: ReturnType<typeof freshness> }) {
  const cls = { live: 'text-emerald-500', delayed: 'text-amber-500', offline: 'text-red-500', none: 'text-slate-300' }[f]
  const Icon = f === 'live' ? Signal : f === 'delayed' ? SignalLow : SignalZero
  return <Icon size={18} className={cls} />
}

type SortKey = 'name' | 'site' | 'last' | 'issues'

function DeviceTable({ items, byDev }: { items: { d: DeviceListRow; kind: DeviceKind }[]; byDev: Map<string, LatestRow[]> }) {
  const navigate = useNavigate()
  const [sort, setSort] = useState<{ key: SortKey; asc: boolean }>({ key: 'name', asc: true })
  const sorted = [...items].sort((a, b) => {
    const k = sort.key
    const c =
      k === 'name' ? a.d.name.localeCompare(b.d.name)
      : k === 'site' ? a.d.site_name.localeCompare(b.d.site_name)
      : k === 'issues' ? a.d.open_issues - b.d.open_issues
      : (a.d.last_data_at ?? '').localeCompare(b.d.last_data_at ?? '')
    return sort.asc ? c : -c
  })
  const Th = ({ k, children, className = '' }: { k?: SortKey; children: ReactNode; className?: string }) => (
    <th className={`px-4 py-3 text-left text-[12px] font-semibold uppercase tracking-wider text-slate-500 ${className}`}>
      {k ? (
        <button type="button" onClick={() => setSort((s) => ({ key: k, asc: s.key === k ? !s.asc : true }))}
          className={`inline-flex items-center gap-1 transition hover:text-water-600 ${sort.key === k ? 'text-water-600' : ''}`}>
          {children}<ArrowDownUp size={12} />
        </button>
      ) : children}
    </th>
  )
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200">
      <table className="w-full min-w-[980px] text-sm">
        <thead className="border-b border-slate-200 bg-slate-50/80">
          <tr>
            <Th className="w-28">&nbsp;</Th>
            <Th k="name">Device</Th>
            <Th>Device type</Th>
            <Th k="site">Site</Th>
            <Th>Current reading</Th>
            <Th k="last">Last reading</Th>
            <Th k="issues" className="text-center">Issues</Th>
            <Th className="text-right">Action</Th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {sorted.map(({ d, kind }, i) => {
            const f = freshness(d.last_data_at)
            const kr = keyReading(kind, byDev.get(d.code) ?? [])
            return (
              <tr key={d.code} onClick={() => navigate(`/devices/${d.code}`)} style={{ animationDelay: `${Math.min(i, 20) * 25}ms` }}
                className="group animate-fade-up cursor-pointer transition-colors hover:bg-water-50/70">
                <td className="px-4 py-2.5">
                  <div className="flex items-center gap-2">
                    <span className={`flex h-10 w-10 items-center justify-center rounded-full bg-gradient-to-br ${KIND_TINT[kind]} text-white shadow-sm transition group-hover:scale-110`}>
                      {KIND_ICON[kind]}
                    </span>
                    <span title={f === 'none' ? 'No readings' : `Last reading ${timeAgo(d.last_data_at)}`}><SignalIcon f={f} /></span>
                  </div>
                </td>
                <td className="px-4 py-2.5">
                  <div className="font-semibold text-ink group-hover:text-water-700">{d.name}</div>
                  <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">{d.vendor_device_id ?? 'ID pending'}{d.has_sample && <SampleChip all={d.all_sample} />}</div>
                </td>
                <td className="px-4 py-2.5 text-slate-600">{mirrantType(d.vendor_device_type)}</td>
                <td className="px-4 py-2.5 text-slate-600">{d.site_name}</td>
                <td className={`px-4 py-2.5 font-medium tabular-nums ${kr.bad ? 'text-red-600' : 'text-ink'}`}>
                  {d.tags_with_data === 0 ? <span className="font-normal text-slate-400">no readings</span> : kr.text}
                </td>
                <td className="px-4 py-2.5 text-slate-500" title={formatIST(d.last_data_at)}>{d.last_data_at ? timeAgo(d.last_data_at) : 'never'}</td>
                <td className="px-4 py-2.5 text-center">
                  {d.open_issues > 0
                    ? <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-700">{d.open_issues}</span>
                    : <span className="text-xs text-slate-300">0</span>}
                </td>
                <td className="px-4 py-2.5" onClick={(e) => e.stopPropagation()}>
                  <div className="flex items-center justify-end gap-1">
                    <Link to={`/devices/${d.code}`} title="Open dashboard" className="rounded-full p-2 text-water-600 transition hover:bg-water-400 hover:text-navy"><Eye size={17} /></Link>
                    <Link to={`/devices/${d.code}?view=trends`} title="Trends" className="rounded-full p-2 text-water-600 transition hover:bg-water-400 hover:text-navy"><LineChart size={17} /></Link>
                    <Link to={`/sites/${d.site_code}`} title="Site" className="rounded-full p-2 text-slate-500 transition hover:bg-water-400 hover:text-navy"><MapPin size={17} /></Link>
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {!sorted.length && <div className="p-8 text-center text-sm text-slate-400">No devices match.</div>}
    </div>
  )
}

export function Devices() {
  const devices = useLoad(api.devices, null, 60_000)
  const latest = useLoad(api.latest, null, 60_000)
  const [kind, setKind] = useState<'all' | DeviceKind>('all')
  const [health, setHealth] = useState<'all' | 'live' | 'delayed' | 'offline'>('all')
  const [view, setView] = useState<'table' | 'cards'>(() => (localStorage.getItem('wg.devices.view') as 'table' | 'cards') || 'table')
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const setQ = (v: string) => setParams(v ? { q: v } : {}, { replace: true })
  const pickView = (v: 'table' | 'cards') => { localStorage.setItem('wg.devices.view', v); setView(v) }

  const byDev = latestByDevice(latest.data ?? [])
  const list = (devices.data ?? []).map((d) => ({ d, kind: deviceKind(d, byDev.get(d.code)) }))
  // A device with no readings at all counts as offline.
  const healthOf = (d: DeviceListRow) => { const f = freshness(d.last_data_at); return f === 'none' ? 'offline' : f }
  const shown = list.filter((x) => (health === 'all' || healthOf(x.d) === health) && (kind === 'all' || x.kind === kind) && (!q || `${x.d.name} ${x.d.vendor_device_id} ${x.d.site_name}`.toLowerCase().includes(q.toLowerCase())))
  const online = list.filter((x) => freshness(x.d.last_data_at) !== 'none').length

  return (
    <>
      <PageHeader title="Devices" subtitle={`${list.length} Mirrant devices · ${online} reporting · ${list.length - online} silent`}>
        <div className="flex items-center gap-2">
          <select value={health} onChange={(e) => setHealth(e.target.value as typeof health)} aria-label="Health filter"
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-water-400">
            <option value="all">All health</option>
            <option value="live">Online</option>
            <option value="delayed">Delayed</option>
            <option value="offline">Offline</option>
          </select>
          <label className="relative">
            <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search device, ID or site"
              className="w-72 rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm outline-none transition focus:border-water-400 focus:ring-4 focus:ring-water-400/15" />
          </label>
          <div className="flex rounded-lg border border-slate-200 p-0.5">
            {([['table', <List key="l" size={16} />], ['cards', <LayoutGrid key="g" size={16} />]] as const).map(([v, icon]) => (
              <button key={v} type="button" title={v === 'table' ? 'List' : 'Cards'} onClick={() => pickView(v)}
                className={`rounded-md p-1.5 transition ${view === v ? 'bg-water-400 text-navy' : 'text-slate-400 hover:text-ink'}`}>{icon}</button>
            ))}
          </div>
        </div>
      </PageHeader>

      <div className="mb-5 flex flex-wrap gap-2">
        {(['all', 'station', 'analyser', 'flowmeter', 'level'] as const).map((k) => {
          const n = k === 'all' ? list.length : list.filter((x) => x.kind === k).length
          return (
            <button key={k} type="button" onClick={() => setKind(k)}
              className={`flex items-center gap-2 rounded-full px-3.5 py-1.5 text-sm font-medium transition ${kind === k ? 'bg-water-400 text-navy shadow-md shadow-water-400/30' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:ring-slate-300'}`}>
              {k === 'all' ? <GaugeIcon size={16} /> : KIND_ICON[k]}
              {k === 'all' ? 'All devices' : KIND_LABEL[k]}
              <span className={`rounded-md px-1.5 text-xs ${kind === k ? 'bg-white/50' : 'bg-slate-100'}`}>{n}</span>
            </button>
          )
        })}
      </div>

      {devices.loading && !devices.data && <Loading />}
      {devices.error && <Notice kind="error">{devices.error}</Notice>}
      {devices.data && (view === 'table' ? (
        <DeviceTable key={`${kind}/${health}/${q}`} items={shown} byDev={byDev} />
      ) : (
        <div key={`${kind}/${health}/${q}`} className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {shown.map((x, i) => (
            <DeviceCard key={x.d.code} d={x.d} kind={x.kind} rows={byDev.get(x.d.code) ?? []} index={i} />
          ))}
        </div>
      ))}
    </>
  )
}
