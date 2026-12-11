import { ArrowLeft, Info, LayoutDashboard, LineChart, MapPin, Plus } from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api, qa, type DeviceListRow, type TagRow } from '../api'
import { MAX_SERIES, MultiTrend, SERIES_COLORS } from '../components/MultiTrend'
import { FreshDot, Loading, Notice, SampleChip } from '../components/ui'
import { CounterTile, FlowPipe, Gauge, Lamp, PumpWidget, TankWidget } from '../components/widgets'
import { deviceKind, KIND_LABEL, mirrantSections, mirrantType } from '../deviceKinds'
import { fmtNum, formatIST, freshness, outOfRange, timeAgo, useLoad } from '../hooks'

function Widget({ tag, selected, onSelect, index, wide = false, children }: { tag: TagRow; selected: boolean; onSelect: () => void; index: number; wide?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onSelect}
      style={{ animationDelay: `${index * 50}ms` }}
      className={`animate-fade-up rounded-2xl border bg-white p-4 text-left transition duration-300 hover:-translate-y-0.5 hover:shadow-lg ${wide ? 'sm:col-span-2' : ''} ${
        selected ? 'border-water-500 shadow-lg shadow-water-500/10 ring-4 ring-water-500/10' : 'border-slate-200'
      }`}
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="text-[13px] font-medium text-slate-600">{tag.name}</span>
        <span className="text-[10px] text-slate-400">{timeAgo(tag.last_ts)}</span>
      </div>
      {children}
    </button>
  )
}

function SectionWidgets({ tags, selected, onSelect }: { tags: TagRow[]; selected: string | null; onSelect: (c: string) => void }) {
  const byCode = new Map(tags.map((t) => [t.code, t]))
  const pumps = tags.filter((t) => /^P\d_STATUS$/.test(t.code))
  const handled = new Set<string>()
  const out: ReactNode[] = []
  let i = 0
  const w = (t: TagRow, node: ReactNode, wide = false) => {
    handled.add(t.code)
    out.push(
      <Widget key={t.code} tag={t} index={i++} wide={wide} selected={selected === t.code} onSelect={() => onSelect(t.code)}>
        {node}
      </Widget>,
    )
  }

  for (const p of pumps) {
    const n = p.code[1]
    const run = byCode.get(`P${n}_RUN_HOURS`)
    const today = byCode.get(`P${n}_TODAY_RUN_HOURS`)
    w(p, <PumpWidget label={`Pump ${n}`} running={p.last_value === null ? null : p.last_value >= 0.5} runHours={run?.last_value} todayHours={today?.last_value} />)
  }
  for (const t of tags) {
    if (handled.has(t.code)) continue
    if (t.quantity === 'level') w(t, <TankWidget value={t.last_value} max={t.range_max} unit={t.unit} label={t.name} />, true)
    else if (t.quantity === 'flow_rate') w(t, <div className="space-y-3"><FlowPipe value={t.last_value} unit={t.unit} /></div>, true)
    else if (['pressure', 'ph', 'turbidity', 'chlorine'].includes(t.quantity))
      w(t, <div className="flex justify-center"><Gauge value={t.last_value} min={t.range_min} max={t.quantity === 'pressure' ? 10 : t.quantity === 'turbidity' ? 10 : t.range_max} unit={t.unit} /></div>)
    else if (t.kind === 'digital') w(t, <Lamp label={t.code} on={t.last_value === null ? null : t.last_value >= 0.5} />)
    else if (t.kind === 'state') w(t, <Lamp label={t.name} on={t.last_value === null ? null : t.last_value >= 0.5} />)
    else
      w(t, <CounterTile label={t.kind.replace('_', ' ')} value={t.last_value} unit={t.unit} sub={t.kind === 'counter' ? 'cumulative' : undefined} />)
  }
  return <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">{out}</div>
}

type View = 'dashboard' | 'trends' | 'info'

const VIEWS: { key: View; label: string; icon: ReactNode }[] = [
  { key: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard size={16} /> },
  { key: 'trends', label: 'Trends', icon: <LineChart size={16} /> },
  { key: 'info', label: 'Information', icon: <Info size={16} /> },
]

function InfoView({ d, tags, onTrend }: { d: DeviceListRow; tags: TagRow[]; onTrend: (code: string) => void }) {
  const rows: [string, ReactNode][] = [
    ['Mirrant device ID', <span className="font-mono">{d.vendor_device_id ?? 'pending'}</span>],
    ['Device type (Mirrant)', mirrantType(d.vendor_device_type)],
    ['Category', KIND_LABEL[deviceKind(d, tags)]],
    ['Site', <Link to={`/sites/${d.site_code}`} className="text-water-600 hover:underline">{d.site_name}</Link>],
    ['Status', d.status],
    ['Last reading', d.last_data_at ? `${formatIST(d.last_data_at)} (${timeAgo(d.last_data_at)})` : 'never'],
    ['Tags with data', `${d.tags_with_data} of ${d.tag_count}`],
    ['Last calibration', d.last_calibration_on ?? 'no certificate on record'],
    ['Open issues', d.open_issues],
    ['Data', d.all_sample ? 'Sample data (prototype)' : d.has_sample ? 'Mirrant readings + sample data for empty tags' : 'Mirrant readings'],
  ]
  if (d.notes) rows.push(['Notes', d.notes])
  return (
    <div className="grid gap-5 xl:grid-cols-[360px_1fr]">
      <section className="animate-fade-up overflow-hidden rounded-lg border border-slate-200">
        <div className="border-b border-slate-200 bg-slate-50/70 px-5 py-2.5 text-[12px] font-semibold uppercase tracking-wider text-slate-500">Device information</div>
        <dl className="divide-y divide-slate-100 text-sm">
          {rows.map(([k, v]) => (
            <div key={k} className="grid grid-cols-[150px_1fr] gap-3 px-5 py-2.5">
              <dt className="text-slate-500">{k}</dt>
              <dd className="font-medium text-ink">{v}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section className="animate-fade-up overflow-hidden rounded-lg border border-slate-200" style={{ animationDelay: '80ms' }}>
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50/70 px-5 py-2.5">
          <span className="text-[12px] font-semibold uppercase tracking-wider text-slate-500">Tags ({tags.length})</span>
          <span className="text-[11px] text-slate-400">Click a row to open its trend</span>
        </div>
        <div className="max-h-[560px] overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-white text-[11px] uppercase tracking-wider text-slate-500 shadow-[0_1px_0_#e2e8f0]">
              <tr>
                <th className="px-4 py-2 text-left">Tag</th>
                <th className="px-4 py-2 text-left">Code</th>
                <th className="px-4 py-2 text-right">Expected range</th>
                <th className="px-4 py-2 text-right">Latest value</th>
                <th className="px-4 py-2 text-right">Last reading</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {tags.map((t) => {
                const bad = outOfRange(t.last_value, t.range_min, t.range_max)
                return (
                  <tr key={t.code} onClick={() => t.last_ts && onTrend(t.code)}
                    className={`transition-colors ${t.last_ts ? 'cursor-pointer hover:bg-water-50/70' : 'opacity-50'}`}>
                    <td className="px-4 py-2">{t.name}</td>
                    <td className="px-4 py-2 font-mono text-[11px] text-slate-400">{t.code}</td>
                    <td className="px-4 py-2 text-right text-slate-500 tabular-nums">
                      {t.range_min !== null || t.range_max !== null ? `${fmtNum(t.range_min)} – ${fmtNum(t.range_max)} ${t.unit ?? ''}` : '—'}
                    </td>
                    <td className={`px-4 py-2 text-right font-semibold tabular-nums ${bad ? 'text-red-600' : ''}`}>{fmtNum(t.last_value, t.unit)}</td>
                    <td className="px-4 py-2 text-right text-slate-500" title={formatIST(t.last_ts)}>{t.last_ts ? timeAgo(t.last_ts) : 'no data'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}

function TrendsView({ code, tags, chosen, setChosen }: { code: string; tags: TagRow[]; chosen: string[]; setChosen: (c: string[]) => void }) {
  const sections = mirrantSections(tags.filter((t) => t.last_ts))
  const toggle = (c: string) =>
    setChosen(chosen.includes(c) ? chosen.filter((x) => x !== c) : chosen.length >= MAX_SERIES ? chosen : [...chosen, c])
  return (
    <div className="grid gap-5 xl:grid-cols-[260px_1fr]">
      <aside className="animate-fade-up overflow-hidden rounded-lg border border-slate-200">
        <div className="border-b border-slate-200 bg-slate-50/70 px-4 py-2.5 text-[12px] font-semibold uppercase tracking-wider text-slate-500">
          Pick up to {MAX_SERIES} tags
        </div>
        <div className="side-scroll max-h-[620px] overflow-y-auto p-2">
          {sections.map((s) => (
            <div key={s.key} className="mb-2">
              <div className="px-2 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-400">{s.label}</div>
              {s.tags.map((t) => {
                const on = chosen.includes(t.code)
                const full = !on && chosen.length >= MAX_SERIES
                return (
                  <button key={t.code} type="button" disabled={full} onClick={() => toggle(t.code)}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] transition ${on ? 'bg-water-50 font-medium text-ink' : 'text-slate-600 hover:bg-slate-50'} disabled:opacity-40`}>
                    <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded border"
                      style={on ? { background: SERIES_COLORS[chosen.indexOf(t.code)], borderColor: SERIES_COLORS[chosen.indexOf(t.code)] } : { borderColor: '#cbd5e1' }} />
                    <span className="flex-1 truncate">{t.name}</span>
                    <span className="text-[11px] text-slate-400">{t.unit}</span>
                  </button>
                )
              })}
            </div>
          ))}
        </div>
      </aside>
      <section className="animate-fade-up rounded-lg border border-slate-200 p-5" style={{ animationDelay: '80ms' }}>
        {chosen.length ? (
          <MultiTrend deviceCode={code} tags={tags} selected={chosen} onRemove={(c) => setChosen(chosen.filter((x) => x !== c))} height={420} />
        ) : (
          <div className="flex h-[420px] items-center justify-center text-sm text-slate-400">Pick a tag on the left to draw it.</div>
        )}
      </section>
    </div>
  )
}

export function DeviceDetail() {
  const { code = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const device = useLoad(() => api.device(code), code, 60_000)
  const tags = useLoad(() => api.tags(code), code, 60_000)
  const issues = useLoad(() => qa.issues({ status: 'active' }), code)
  const sections = useMemo(() => mirrantSections(tags.data ?? []), [tags.data])
  const view = (params.get('view') as View) || 'dashboard'
  const active = sections.find((s) => s.key === params.get('section')) ?? sections[0]
  const [chosen, setChosen] = useState<string[]>([])

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params)
    next.set(k, v)
    setParams(next, { replace: true })
  }

  // Dashboard: the first series follows the selected widget of the open section.
  useEffect(() => {
    if (view !== 'dashboard' || !active) return
    if (!chosen.length || !active.tags.some((t) => t.code === chosen[0])) {
      const first = active.tags.find((t) => t.last_value !== null) ?? active.tags[0]
      setChosen([first.code])
    }
  }, [active, chosen, view])

  // Trends: start with something useful drawn.
  useEffect(() => {
    if (view === 'trends' && !chosen.length && tags.data) {
      const first = tags.data.find((t) => t.last_ts && t.kind !== 'digital')
      if (first) setChosen([first.code])
    }
  }, [view, chosen.length, tags.data])

  if (device.loading && !device.data) return <Loading />
  if (device.error) return <Notice kind="error">{device.error}</Notice>
  const d = device.data!
  const kind = deviceKind(d, tags.data)
  const f = freshness(d.last_data_at)
  const devIssues = (issues.data ?? []).filter((i) => i.device_code === d.code && i.severity !== 'info')
  const pickWidget = (c: string) => setChosen([c, ...chosen.slice(1).filter((x) => x !== c)])
  const compareCandidates = (active?.tags ?? []).filter((t) => t.last_ts && !chosen.includes(t.code))

  return (
    <>
      <Link to="/devices" className="mb-4 inline-flex items-center gap-1 text-sm text-water-600 hover:underline">
        <ArrowLeft size={14} /> All devices
      </Link>

      <div className="relative mb-5 animate-fade-up overflow-hidden rounded-2xl bg-gradient-to-br from-navy via-navy-700 to-water-600 p-6 text-white shadow-lg">
        <svg className="absolute bottom-0 left-0 h-10 w-[200%] animate-wave opacity-20" viewBox="0 0 200 12" preserveAspectRatio="none">
          <path d="M0 6 Q12.5 0 25 6 T50 6 T75 6 T100 6 T125 6 T150 6 T175 6 T200 6 V12 H0 Z" fill="white" />
        </svg>
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-xs font-semibold uppercase tracking-widest text-water-200">{KIND_LABEL[kind]} · {mirrantType(d.vendor_device_type)}</div>
            <h1 className="mt-1 text-2xl font-semibold">{d.name}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-sky-100/80">
              <span className="font-mono">{d.vendor_device_id ?? 'ID pending'}</span>
              {d.has_sample && <SampleChip all={d.all_sample} dark />}
              <Link to={`/sites/${d.site_code}`} className="inline-flex items-center gap-1 hover:text-white hover:underline"><MapPin size={13} />{d.site_name}</Link>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <div className="flex items-center gap-2 rounded-xl bg-white/10 px-3 py-2 text-sm backdrop-blur">
              <FreshDot f={f} />
              <div>
                <div className="font-semibold">{f === 'live' ? 'Online' : f === 'delayed' ? 'Delayed' : f === 'offline' ? 'Offline' : 'No data'}</div>
                <div className="text-[11px] text-sky-100/70">{d.last_data_at ? formatIST(d.last_data_at) : 'never reported'}</div>
              </div>
            </div>
            <div className="rounded-xl bg-white/10 px-3 py-2 text-sm backdrop-blur">
              <div className="font-semibold">{d.tags_with_data}/{d.tag_count}</div>
              <div className="text-[11px] text-sky-100/70">tags with data</div>
            </div>
            <Link to="/quality?status=active" className={`rounded-xl px-3 py-2 text-sm backdrop-blur transition hover:bg-white/20 ${devIssues.length ? 'bg-amber-400/25' : 'bg-white/10'}`}>
              <div className="font-semibold">{devIssues.length}</div>
              <div className="text-[11px] text-sky-100/70">open issues</div>
            </Link>
          </div>
        </div>
      </div>

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200">
        <div className="flex gap-1">
          {VIEWS.map((v) => (
            <button key={v.key} type="button" onClick={() => setParam('view', v.key)}
              className={`-mb-px inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition ${view === v.key ? 'border-water-400 text-navy' : 'border-transparent text-slate-500 hover:text-ink'}`}>
              {v.icon}{v.label}
            </button>
          ))}
        </div>
        {devIssues.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pb-2">
            {devIssues.slice(0, 4).map((i) => (
              <Link key={i.id} to={`/quality?issue=${i.id}`} className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ring-1 ring-inset transition hover:shadow ${i.severity === 'critical' ? 'bg-red-50 text-red-700 ring-red-600/20' : 'bg-amber-50 text-amber-700 ring-amber-600/20'}`}>
                {i.rule_name}{i.tag_name ? ` · ${i.tag_name}` : ''}
              </Link>
            ))}
            {devIssues.length > 4 && <span className="px-1 text-[11px] text-slate-400">+{devIssues.length - 4} more</span>}
          </div>
        )}
      </div>

      {tags.loading && !tags.data ? <Loading /> : view === 'info' ? (
        <InfoView d={d} tags={tags.data ?? []} onTrend={(c) => { setChosen([c]); setParam('view', 'trends') }} />
      ) : d.tags_with_data === 0 ? (
        <Notice kind="info">No readings for this device yet. See the Information tab for its tags.</Notice>
      ) : view === 'trends' ? (
        <TrendsView code={d.code} tags={tags.data ?? []} chosen={chosen} setChosen={setChosen} />
      ) : (
        <>
          <div className="mb-5 flex gap-1 overflow-x-auto rounded-xl bg-slate-50 p-1 ring-1 ring-slate-200">
            {sections.map((s) => (
              <button key={s.key} type="button" onClick={() => setParam('section', s.key)}
                className={`whitespace-nowrap rounded-lg px-4 py-2 text-sm font-medium transition-all duration-300 ${
                  s.key === active?.key ? 'bg-water-400 text-navy shadow-md shadow-water-400/40' : 'text-slate-500 hover:bg-white hover:text-ink'
                }`}>
                {s.label}
              </button>
            ))}
          </div>

          {active && (
            <div key={active.key}>
              <SectionWidgets tags={active.tags} selected={chosen[0] ?? null} onSelect={pickWidget} />
            </div>
          )}

          {chosen.length > 0 && (
            <section className="mt-6 animate-fade-up overflow-hidden rounded-lg border border-slate-200">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-5 py-2.5">
                <span className="text-[12px] font-semibold uppercase tracking-wider text-slate-500">Trend · click a widget above to change it</span>
                {compareCandidates.length > 0 && chosen.length < MAX_SERIES && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-slate-400">Compare with</span>
                    {compareCandidates.slice(0, 6).map((t) => (
                      <button key={t.code} type="button" onClick={() => setChosen([...chosen, t.code])}
                        className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-600 transition hover:border-water-400 hover:bg-water-400 hover:text-navy">
                        <Plus size={11} />{t.name}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <div className="p-5">
                <MultiTrend deviceCode={d.code} tags={tags.data ?? []} selected={chosen} onRemove={(c) => setChosen(chosen.filter((x) => x !== c))} />
              </div>
            </section>
          )}
        </>
      )}
    </>
  )
}
