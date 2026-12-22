import { BriefingCard, MemoryCard, SupervisorCard, TankCard } from '../components/AiCards'
import { Activity, AlertOctagon, ArrowRight, Droplets, Factory, FlaskConical, Gauge, Waves, Zap } from 'lucide-react'
import { useMemo, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Cell, ComposedChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { bucketRows, ChartTypePicker, seriesFor, useChartKind, type ChartKind } from '../components/ChartType'
import { api, qa, type LatestRow } from '../api'
import { SiteCard } from '../components/SiteCard'
import { Card, ChartSkeleton, Kpi, Loading, Notice, PageHeader } from '../components/ui'
import { AnimatedValue } from '../components/widgets'
import { fmtNum, formatIST, outOfRange, STAGES, timeAgo, useLoad } from '../hooks'

const REFRESH_MS = 60_000
const RAW_METERS = [
  { device: 'DEV-MA262FM_AM2', label: 'Inlet meter 1', color: '#005A9C' },
  { device: 'DEV-MA262FM_AM3', label: 'Inlet meter 2', color: '#60C1E5' },
]
const SUPPLY_TYPES = STAGES.find((s) => s.key === 'supply')!.types
const TANK_TYPES = ['glbr', 'glsr', 'sump']

const sum = (rows: LatestRow[]) => rows.reduce((a, r) => a + (r.value ?? 0), 0)

type Line = { device: string; tag: string; label: string; color: string }
const LINE_COLORS = ['#005A9C', '#60C1E5', '#1B365D', '#10b981', '#f59e0b', '#a78bfa']

/** Flow for the last 24 h per meter; drawn as stacked area, lines, bars or each meter's share. */
const FLOW_KINDS: ChartKind[] = ['stacked', 'line', 'bar', 'share']

function FlowChart({ lines }: { lines: Line[] }) {
  const [kind, setKind] = useChartKind('overview.flow', FLOW_KINDS)
  const res = useLoad(() => Promise.all(lines.map((m) => api.series(m.device, m.tag, 24))), lines.map((l) => l.device + l.tag).join(','), REFRESH_MS)
  const keys = lines.map((m) => m.device + m.tag)
  const data = useMemo(() => {
    if (!res.data) return []
    // Readings outside the meter's range (e.g. Kottakonda FM2 spikes) are faults, not flow: leave them out.
    const pts = res.data.map((s) => s.points
      .filter((p) => p.v !== null && p.v >= (s.tag.range_min ?? -Infinity) && p.v <= (s.tag.range_max ?? Infinity))
      .map((p) => [new Date(p.t).getTime(), p.v as number] as const))
    const times = [...new Set(pts.flatMap((p) => p.map(([t]) => t)))].sort((a, b) => a - b)
    const idx = pts.map(() => 0)
    const cur = pts.map(() => 0)
    return times.map((t) => {
      const row: Record<string, number> = { t }
      pts.forEach((p, i) => {
        while (idx[i] < p.length && p[idx[i]][0] <= t) cur[i] = p[idx[i]++][1]
        row[lines[i].device + lines[i].tag] = cur[i]
      })
      return row
    })
  }, [res.data])
  const bars = useMemo(() => bucketRows(data as ({ t: number } & Record<string, number>)[], keys, 48), [data]) // keys follow res.data
  // Time-weighted average flow per meter over the window, for the share view.
  const share = useMemo(() => lines.map((m, i) => {
    const k = keys[i]
    let area = 0, span = 0
    for (let j = 0; j + 1 < data.length; j++) { const dt = data[j + 1].t - data[j].t; area += (data[j][k] ?? 0) * dt; span += dt }
    return { name: m.label, color: m.color, value: span ? area / span : 0 }
  }), [data]) // lines and keys only change together with res.data
  const shareTotal = share.reduce((a, s) => a + s.value, 0)

  if (res.loading && !res.data) return <ChartSkeleton height={260} />
  if (res.error) return <Notice kind="error">{res.error}</Notice>
  return (
    <div>
      <div className="mb-2 flex justify-end"><ChartTypePicker value={kind} options={FLOW_KINDS} onChange={setKind} /></div>
      <div key={kind} className="animate-chart-in">
        {kind === 'share' ? (
          <div className="flex h-[260px] flex-col items-center gap-4 sm:flex-row">
            <div className="relative h-full min-h-0 w-full sm:w-1/2">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={share} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="88%" paddingAngle={2} stroke="#fff" strokeWidth={2} animationDuration={800}>
                    {share.map((s) => <Cell key={s.name} fill={s.color} />)}
                  </Pie>
                  <Tooltip formatter={(v) => [fmtNum(Number(v), 'm3/h'), '']} contentStyle={{ borderRadius: 10, border: '1px solid #e2e8f0', fontSize: 12 }} />
                </PieChart>
              </ResponsiveContainer>
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-[11px] uppercase tracking-wider text-slate-400">Avg total</span>
                <span className="text-lg font-bold tabular-nums text-ink">{fmtNum(shareTotal, 'm3/h')}</span>
              </div>
            </div>
            <ul className="w-full space-y-2 text-[12.5px] sm:w-1/2">
              {[...share].sort((a, b) => b.value - a.value).map((s) => (
                <li key={s.name} className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: s.color }} />
                  <span className="truncate text-slate-600">{s.name}</span>
                  <span className="ml-auto font-semibold tabular-nums text-ink">{fmtNum(s.value, 'm3/h')}</span>
                  <span className="w-11 text-right tabular-nums text-slate-400">{shareTotal ? Math.round((s.value / shareTotal) * 100) : 0}%</span>
                </li>
              ))}
              <li className="pt-1 text-[11px] text-slate-400">Time-weighted average over the last 24 hours.</li>
            </ul>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height={260}>
            <ComposedChart data={kind === 'bar' ? bars : data} margin={{ top: 6, right: 8, bottom: 0, left: 0 }}>
              <defs>
                {lines.map((m) => (
                  <linearGradient key={m.device + m.tag} id={`g-${m.device}${m.tag}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={m.color} stopOpacity={0.45} />
                    <stop offset="100%" stopColor={m.color} stopOpacity={0.05} />
                  </linearGradient>
                ))}
              </defs>
              <CartesianGrid stroke="#eef2f6" vertical={false} />
              <XAxis dataKey="t" type="number" scale="time" domain={['dataMin', 'dataMax']} padding={kind === 'bar' ? { left: 12, right: 12 } : undefined}
                tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} minTickGap={40}
                tickFormatter={(ms) => new Date(ms).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })} />
              <YAxis tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={false} width={52} tickFormatter={(v) => fmtNum(v)} />
              <Tooltip
                cursor={kind === 'bar' ? { fill: 'rgb(96 193 229 / 0.12)' } : { stroke: '#60C1E5', strokeWidth: 1.5 }}
                content={({ active, payload, label }) => active && payload?.length ? (
                  <div className="rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-xs shadow-lg">
                    <div className="mb-1 font-semibold text-slate-600">{formatIST(new Date(label as number).toISOString())}{kind === 'bar' ? ' · avg' : ''}</div>
                    {payload.map((p) => (
                      <div key={String(p.dataKey)} className="flex justify-between gap-4">
                        <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: lines.find((m) => m.device + m.tag === p.dataKey)?.color }} />{lines.find((m) => m.device + m.tag === p.dataKey)?.label}</span><b>{fmtNum(p.value as number, 'm3/h')}</b>
                      </div>
                    ))}
                    <div className="mt-1 flex justify-between gap-4 border-t border-slate-100 pt-1 font-semibold">
                      <span>Total</span><span>{fmtNum(payload.reduce((a, p) => a + Number(p.value ?? 0), 0), 'm3/h')}</span>
                    </div>
                  </div>
                ) : null}
              />
              {lines.map((m) => seriesFor(kind, { dataKey: m.device + m.tag, color: m.color, gradientId: `g-${m.device}${m.tag}`, stack: true }))}
            </ComposedChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  )
}

/** One stage box of the scheme schematic. */
function StageBox({ n, title, icon, lines, to }: { n: number; title: string; icon: ReactNode; lines: [string, ReactNode][]; to: string }) {
  return (
    <Link to={to} style={{ animationDelay: `${n * 90}ms` }}
      className="group relative z-10 flex animate-fade-up flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition duration-300 hover:-translate-y-1 hover:border-water-400 hover:shadow-lg">
      <div className="mb-3 flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-gradient-to-br from-water-400 to-water-600 text-white shadow-md transition group-hover:scale-110">{icon}</span>
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-widest text-slate-400">Stage {n}</div>
          <div className="font-semibold text-ink">{title}</div>
        </div>
      </div>
      <div className="space-y-1.5">
        {lines.map(([k, v]) => (
          <div key={k} className="flex items-baseline justify-between gap-2 text-[13px]">
            <span className="text-slate-500">{k}</span>
            <span className="font-semibold tabular-nums text-ink">{v}</span>
          </div>
        ))}
      </div>
    </Link>
  )
}

export function Overview() {
  const health = useLoad(api.health)
  const sites = useLoad(api.sites, null, REFRESH_MS)
  const latest = useLoad(api.latest, null, REFRESH_MS)
  const critical = useLoad(() => qa.issues({ status: 'active', severity: 'critical' }), null, 120_000)
  const usage = useLoad(api.usage, null, 300_000)
  const db = health.data?.database

  const rows = latest.data ?? []
  const bySite = new Map<string, LatestRow[]>()
  for (const r of rows) bySite.set(r.site_code, [...(bySite.get(r.site_code) ?? []), r])

  const rawFlow = sum(rows.filter((r) => RAW_METERS.some((m) => m.device === r.device_code) && r.tag_code === 'FLOW_RATE'))
  const pumps = rows.filter((r) => /^P\d_STATUS$/.test(r.tag_code) && r.value !== null)
  const running = pumps.filter((p) => p.value).length
  const chlorine = rows.find((r) => r.vendor_device_id === 'MA262FM_D1' && r.tag_code === 'CHLORINE')
  const chlorineBad = chlorine ? outOfRange(chlorine.value, chlorine.range_min, chlorine.range_max) : false
  // A day's energy above 20,000 kWh is not plausible for one meter here (Yadiki reports a running total).
  const dailyKwh = rows.filter((r) => /^EM\d_DAILY_KWH$/.test(r.tag_code) && r.value !== null)
  const energyRows = dailyKwh.filter((r) => (r.value ?? 0) <= 20_000)
  const energyToday = sum(energyRows)
  const energySkipped = dailyKwh.length - energyRows.length
  const pumpFlow = sum(rows.filter((r) => r.site_type === 'pump_house' && /^(FM\d_)?FLOW_RATE$/.test(r.tag_code)))
  const supplied = sum(rows.filter((r) => SUPPLY_TYPES.includes(r.site_type) && r.tag_code === 'DAILY_VOLUME'))
  const tanks = rows
    .filter((r) => TANK_TYPES.includes(r.site_type) && r.tag_code === 'LEVEL' && r.value !== null)
    .map((r) => {
      const site = sites.data?.find((s) => s.code === r.site_code)
      const top = r.range_max ?? 5
      return { r, name: site?.name ?? r.site_code, pct: Math.max(0, Math.min(100, ((r.value ?? 0) / top) * 100)), bad: outOfRange(r.value, r.range_min, r.range_max) }
    })
    .sort((a, b) => a.name.localeCompare(b.name))
  const goodTanks = tanks.filter((t) => !t.bad)
  const avgTank = goodTanks.length ? goodTanks.reduce((a, t) => a + t.pct, 0) / goodTanks.length : null
  const pumpHouses = (sites.data ?? []).filter((s) => s.site_type === 'pump_house')
  // Pump houses with real (non-sample) flow readings drive the flow chart.
  const flowLines: Line[] = rows
    .filter((r) => r.site_type === 'pump_house' && /^(FM\d_)?FLOW_RATE$/.test(r.tag_code) && r.value !== null && !((r.quality ?? 0) & 64))
    .slice(0, 6)
    .map((r, i) => ({
      device: r.device_code,
      tag: r.tag_code,
      label: `${sites.data?.find((s) => s.code === r.site_code)?.name.replace(' Pump House', '') ?? r.site_code}${r.tag_code.startsWith('FM') ? ` FM${r.tag_code[2]}` : ''}`,
      color: LINE_COLORS[i % LINE_COLORS.length],
    }))
  const newest = rows.map((r) => r.ts).filter(Boolean).sort().at(-1) ?? null

  return (
    <>
      <PageHeader
        title="Scheme overview"
        subtitle={<>JC Nagi Reddy Rural Water Supply Scheme · Tadipatri{newest && <> · as of <b className="font-medium text-ink">{formatIST(newest)}</b></>}</>}
      />

      {health.data && !db?.ok && (
        <div className="mb-6"><Notice kind="error">Database not connected: {db?.error}</Notice></div>
      )}

      {latest.loading && !latest.data ? <Loading /> : (
        <>
          {/* KPI row */}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 2xl:grid-cols-6">
            <Kpi icon={<Droplets size={13} />} label="Raw inflow" value={<AnimatedValue value={rawFlow} unit="m3/h" />} hint="WTP inlet meters" />
            <Kpi icon={<Activity size={13} />} label="Pumps running" value={`${running} / ${pumps.length}`} tone={running ? 'good' : 'warn'} hint="all pump houses" />
            <Kpi icon={<FlaskConical size={13} />} label="Chlorine" value={<AnimatedValue value={chlorine?.value ?? null} unit="mg/L" />}
              tone={chlorineBad ? 'bad' : 'good'} hint={chlorineBad ? 'outside 0–10 mg/L: check analyser' : 'clear water'} />
            <Kpi icon={<Gauge size={13} />} label="Storage" value={<AnimatedValue value={avgTank} unit="%" />} hint={`average of ${goodTanks.length} tanks`} />
            <Kpi icon={<Zap size={13} />} label="Energy today" value={<AnimatedValue value={energyToday} unit="kWh" />} tone="warn" hint={energySkipped ? `${energyRows.length} meters · ${energySkipped} implausible excluded` : `${energyRows.length} energy meters`} />
            <Kpi icon={<AlertOctagon size={13} />} label="Critical issues" value={critical.data?.length ?? '—'} tone={critical.data?.length ? 'bad' : 'good'} hint="open data issues" />
          </div>

          <SupervisorCard />
          <MemoryCard />
          <BriefingCard />
          <TankCard />

          {/* Scheme schematic */}
          <Card className="mt-6" title="Scheme flow" action={<span className="text-[11px] text-slate-400">click a stage to open its sites</span>}>
            <div className="relative grid gap-4 md:grid-cols-4">
              <div className="pointer-events-none absolute left-[8%] right-[8%] top-1/2 hidden h-2.5 -translate-y-1/2 overflow-hidden rounded-full bg-gradient-to-r from-water-600 to-water-400 md:block">
                <div className="pipe-flow h-full w-full animate-flow" />
              </div>
              <StageBox n={1} title="Source & treatment" icon={<Waves size={18} />} to="/sites"
                lines={[['Raw inflow', fmtNum(rawFlow, 'm3/h')], ['Chlorine', <span className={chlorineBad ? 'text-red-600' : ''}>{fmtNum(chlorine?.value ?? null, 'mg/L')}</span>]]} />
              <StageBox n={2} title="Pumping" icon={<Activity size={18} />} to="/sites"
                lines={[['Pumps running', `${running} / ${pumps.length}`], ['Pumped flow', fmtNum(pumpFlow, 'm3/h')]]} />
              <StageBox n={3} title="Storage" icon={<Gauge size={18} />} to="/sites"
                lines={[['Tanks', String(tanks.length)], ['Average level', avgTank === null ? '—' : `${Math.round(avgTank)} %`]]} />
              <StageBox n={4} title="Bulk supply" icon={<Factory size={18} />} to="/sites"
                lines={[['Supply points', String((sites.data ?? []).filter((s) => SUPPLY_TYPES.includes(s.site_type)).length)], ['Supplied (last day)', fmtNum(supplied, 'm3')]]} />
            </div>
          </Card>

          {/* Inflow chart + tank levels */}
          <div className="mt-6 grid gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2" title="Pumped flow · last 24 hours"
              action={<div className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-[11px] text-slate-500">{flowLines.map((m) => <span key={m.device + m.tag} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: m.color }} />{m.label}</span>)}</div>}>
              {flowLines.length ? <FlowChart lines={flowLines} /> : <Loading />}
              <p className="mt-1 text-[11px] text-slate-400">Readings outside a meter's range are left out of the chart; see Data quality.</p>
            </Card>
            <Card title="Storage levels">
              <div className="side-scroll max-h-[260px] space-y-3 overflow-y-auto pr-1">
                {tanks.map((t, i) => (
                  <Link key={t.r.site_code} to={`/sites/${t.r.site_code}`} className="group block" style={{ animationDelay: `${i * 40}ms` }}>
                    <div className="mb-1 flex justify-between text-[12px]">
                      <span className="truncate text-slate-600 group-hover:text-water-600">{t.name}</span>
                      <span className={`font-semibold tabular-nums ${t.bad ? 'text-red-600' : 'text-ink'}`}>{fmtNum(t.r.value, 'm')}</span>
                    </div>
                    <div className="h-2.5 overflow-hidden rounded-full bg-slate-100">
                      <div className={`h-full rounded-full transition-[width] duration-1000 ease-out ${t.bad ? 'bg-red-400' : 'bg-gradient-to-r from-water-600 to-water-400'}`} style={{ width: `${t.pct}%` }} />
                    </div>
                  </Link>
                ))}
              </div>
            </Card>
          </div>

          {/* Pump houses + critical issues */}
          <div className="mt-6 grid gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2" title="Pump houses">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {pumpHouses.map((s) => {
                  const r = bySite.get(s.code) ?? []
                  const ps = r.filter((x) => /^P\d_STATUS$/.test(x.tag_code) && x.value !== null).sort((a, b) => a.tag_code.localeCompare(b.tag_code))
                  const flow = sum(r.filter((x) => /^(FM\d_)?FLOW_RATE$/.test(x.tag_code)))
                  const dev = r[0]?.device_code
                  return (
                    <Link key={s.code} to={dev ? `/devices/${dev}` : `/sites/${s.code}`}
                      className="group rounded-lg border border-slate-200 p-3 transition hover:-translate-y-0.5 hover:border-water-400 hover:shadow-md">
                      <div className="truncate text-[13px] font-semibold text-ink group-hover:text-water-700">{s.name.replace(' Pump House', '')}</div>
                      <div className="mt-2 flex items-center gap-1.5">
                        {ps.length ? ps.map((p) => (
                          <span key={p.tag_code} title={`${p.tag_code.slice(0, 2)} ${p.value ? 'running' : 'stopped'}`}
                            className={`h-3 w-3 rounded-full ${p.value ? 'animate-glow bg-emerald-500' : 'bg-slate-300'}`} />
                        )) : <span className="text-[11px] text-slate-400">no pump signals</span>}
                      </div>
                      <div className="mt-2 flex justify-between text-[12px] text-slate-500">
                        <span>Flow</span><b className="tabular-nums text-ink">{fmtNum(flow, 'm3/h')}</b>
                      </div>
                    </Link>
                  )
                })}
              </div>
            </Card>
            <Card title="Critical issues" action={<Link to="/quality?severity=critical" className="inline-flex items-center gap-1 text-[12px] font-medium text-water-600 hover:underline">All <ArrowRight size={12} /></Link>}>
              <div className="side-scroll max-h-[300px] divide-y divide-slate-100 overflow-y-auto">
                {(critical.data ?? []).slice(0, 8).map((i) => (
                  <Link key={i.id} to={`/quality?issue=${i.id}`} className="flex items-start gap-3 py-2.5 transition hover:bg-slate-50">
                    <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-red-500" />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] font-medium text-ink">{i.rule_name}</div>
                      <div className="truncate text-[11px] text-slate-500">{i.site_name}{i.tag_name ? ` · ${i.tag_name}` : ''}</div>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-400">{timeAgo(i.started_at ?? i.updated_at)}</span>
                  </Link>
                ))}
                {critical.data?.length === 0 && <div className="py-6 text-center text-sm text-slate-400">No critical issues.</div>}
              </div>
            </Card>
          </div>

          {/* Usage: what this scheme holds in WaterGrid (counts only, no plan limits) */}
          <Card className="mt-6" title="Usage">
            {usage.error ? <Notice kind="error">{usage.error}</Notice> : !usage.data ? <Loading /> : (
              <>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-7">
                  {([
                    ['Devices', usage.data.devices, 'registered'],
                    ['Alert rules', usage.data.alert_rules?.total ?? null, usage.data.alert_rules ? `${usage.data.alert_rules.enabled} switched on` : ''],
                    ['Reports', usage.data.reports, 'generated'],
                    ['Contacts', usage.data.contacts, ''],
                    ['SMS sent', usage.data.sms, ''],
                    ['Emails sent', usage.data.email, ''],
                    ['Dashboard widgets', usage.data.widgets, ''],
                  ] as [string, number | null, string][]).map(([label, n, note]) => (
                    <div key={label} className="rounded-lg border border-slate-200 p-3">
                      <div className="text-[12px] text-slate-500">{label}</div>
                      <div className={`mt-1 text-xl font-semibold tabular-nums ${n === null ? 'text-slate-300' : 'text-ink'}`}>{n === null ? '—' : n}</div>
                      <div className="mt-0.5 text-[11px] text-slate-400">{n === null ? 'not tracked yet' : note}</div>
                    </div>
                  ))}
                </div>
                <p className="mt-3 text-[11px] text-slate-400">Counts of what WaterGrid holds. Plan limits from Mirrant are not shown until the team confirms what they mean.</p>
              </>
            )}
          </Card>

          {/* All sites by stage */}
          <h2 className="mb-3 mt-8 text-[12px] font-semibold uppercase tracking-wider text-slate-500">Sites by stage</h2>
          <div className="grid gap-5 xl:grid-cols-4">
            {STAGES.map((stage, i) => {
              const list = (sites.data ?? []).filter((s) => stage.types.includes(s.site_type))
              return (
                <Card key={stage.key} className="bg-slate-50/60"
                  title={<span className="flex items-center gap-2"><span className="flex h-5 w-5 items-center justify-center rounded-full bg-slate-200 text-[11px] font-bold text-slate-600">{i + 1}</span>{stage.label}</span>}
                  action={<span className="text-xs text-slate-400">{list.length}</span>}>
                  <div className="space-y-3">
                    {list.map((s) => <SiteCard key={s.code} site={s} rows={bySite.get(s.code) ?? []} />)}
                  </div>
                </Card>
              )
            })}
          </div>
        </>
      )}
    </>
  )
}
