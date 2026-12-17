import { Activity, ArrowLeft, Droplets, Gauge, Zap } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type LatestRow } from '../api'
import { MultiTrend } from '../components/MultiTrend'
import { DEEP, Legend, MeterSym, NAVY, Pipe, PumpSym, pumpState, PUMP_COLOR, PUMP_WORD, Readout, SchematicFrame, TankSym, useLatestIndex } from '../components/process'
import { Card, Kpi, Loading, Notice, PageHeader } from '../components/ui'
import { AnimatedValue, Lamp } from '../components/widgets'
import { fmtNum, formatIST, freshness, useLoad } from '../hooks'

type Station = { device: string; site: string; name: string; pumps: number[]; meters: number[]; rows: LatestRow[] }

/** Pump houses from the latest readings: one station per device at a pump_house site. */
function stations(rows: LatestRow[], siteNames: Map<string, string>): Station[] {
  const by = new Map<string, LatestRow[]>()
  for (const r of rows) if (r.site_type === 'pump_house') by.set(r.device_code, [...(by.get(r.device_code) ?? []), r])
  return [...by.entries()].map(([device, rs]) => {
    const nums = (re: RegExp) => [...new Set(rs.map((r) => re.exec(r.tag_code)?.[1]).filter(Boolean).map(Number))].sort()
    const meters = nums(/^FM(\d)_FLOW_RATE$/)
    return {
      device,
      site: rs[0].site_code,
      name: (siteNames.get(rs[0].site_code) ?? rs[0].site_code).replace(' Pump House', ''),
      pumps: nums(/^P(\d)_STATUS$/),
      meters: meters.length ? meters : rs.some((r) => r.tag_code === 'FLOW_RATE') ? [0] : [],
      rows: rs,
    }
  }).sort((a, b) => b.pumps.length - a.pumps.length || a.name.localeCompare(b.name))
}

const flowTag = (m: number) => (m ? `FM${m}_FLOW_RATE` : 'FLOW_RATE')
const volTag = (m: number) => (m ? `FM${m}_TODAY_VOLUME` : 'DAILY_VOLUME')

export function Ips() {
  const { device } = useParams()
  const nav = useNavigate()
  const L = useLatestIndex()
  const sites = useLoad(api.sites)

  if (L.loading && !L.rows.length) return <Loading />
  if (L.error) return <Notice kind="error">{L.error}</Notice>

  const list = stations(L.rows, new Map((sites.data ?? []).map((s) => [s.code, s.name])))
  const st = list.find((s) => s.device === device) ?? list[0]
  if (!st) return <Notice kind="info">No pumping stations found.</Notice>

  const v = L.val
  // Register 105: a pump signal older than 1 hour is unknown, not ON or OFF.
  const fresh = (device: string, tag: string) => (freshness(L.row(device, tag)?.ts ?? null) === 'live' ? v(device, tag) : null)
  const d = st.device
  const states = st.pumps.map((n) => pumpState(fresh, d, n))
  const running = states.filter((s) => s === 'run').length
  const flows = st.meters.map((m) => v(d, flowTag(m)))
  const totalFlow = flows.reduce<number>((a, f) => a + (f ?? 0), 0)
  const anyRun = running > 0 || totalFlow > 0
  const sumpTag = st.rows.some((r) => r.tag_code === 'SUMP_LEVEL') ? 'SUMP_LEVEL' : null
  const sump = sumpTag ? L.row(d, sumpTag) : undefined
  const station = v(d, 'STATION_DAILY_KWH')
  const emDaily = st.rows.filter((r) => /^EM\d_DAILY_KWH$/.test(r.tag_code))
  const energy = station ?? emDaily.reduce((a, r) => a + (r.value ?? 0), 0)
  const energyOk = energy <= 20_000
  const digital = st.rows.filter((r) => /^D\d+$/.test(r.tag_code)).sort((a, b) => a.tag_code.localeCompare(b.tag_code))
  const asOf = st.rows.map((r) => r.ts).filter(Boolean).sort().at(-1) ?? null
  const trendTags = [flowTag(st.meters[0] ?? 0), sumpTag, st.rows.some((r) => r.tag_code === 'PT1') ? 'PT1' : null].filter((t): t is string => !!t && st.rows.some((r) => r.tag_code === t))

  // Schematic geometry: pumps stacked between the suction and delivery manifolds.
  const n = Math.max(1, st.pumps.length)
  const gap = n > 1 ? Math.min(90, 250 / (n - 1)) : 0
  const ys = st.pumps.map((_, i) => 215 + (i - (n - 1) / 2) * gap)
  const top = ys.length ? Math.min(...ys) : 215
  const bot = ys.length ? Math.max(...ys) : 215
  const outs = st.meters.length > 1 ? [140, 290] : [215]
  const goDev = () => nav(`/devices/${d}`)

  return (
    <>
      <PageHeader
        title="Intermediate pumping stations"
        subtitle={<>Clear water boosted from the WTP to the GLBRs and bulk consumers{asOf && <> · {st.name} as of <b className="font-medium text-ink">{formatIST(asOf)}</b></>}</>}
      >
        <Link to="/wtp" className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[13px] font-semibold text-ink shadow-sm transition hover:border-water-400">
          <ArrowLeft size={14} /> Treatment plant
        </Link>
      </PageHeader>

      {/* station picker */}
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4 2xl:grid-cols-8">
        {list.map((s, i) => {
          const ss = s.pumps.map((p) => pumpState(fresh, s.device, p))
          const f = s.meters.reduce((a, m) => a + (v(s.device, flowTag(m)) ?? 0), 0)
          const active = s.device === st.device
          return (
            <button key={s.device} type="button" onClick={() => nav(`/ips/${s.device}`)} style={{ animationDelay: `${i * 50}ms` }}
              className={`animate-fade-up rounded-xl border p-3 text-left transition duration-200 hover:-translate-y-0.5 hover:shadow-md ${active ? 'border-water-400 bg-gradient-to-br from-navy to-water-600 text-white shadow-lg' : 'border-slate-200 bg-white'}`}>
              <div className={`truncate text-[13px] font-semibold ${active ? 'text-white' : 'text-ink'}`}>{s.name}</div>
              <div className="mt-2 flex h-3 items-center gap-1">
                {ss.length ? ss.map((x, k) => (
                  <span key={k} className={`h-2.5 w-2.5 rounded-full ${x === 'run' ? 'animate-pulse' : ''}`} style={{ background: PUMP_COLOR[x] }} />
                )) : <span className={`text-[10px] ${active ? 'text-white/70' : 'text-slate-400'}`}>flow meter only</span>}
              </div>
              <div className={`mt-1.5 text-[12px] tabular-nums ${active ? 'text-water-200' : 'text-slate-500'}`}>{fmtNum(f, 'm3/h')}</div>
            </button>
          )
        })}
      </div>

      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi icon={<Activity size={13} />} label="Pumps running" value={states.some((s) => s !== 'none') ? `${running} / ${st.pumps.length}` : '—'} tone={running ? 'good' : 'warn'} hint={st.name} />
        <Kpi icon={<Droplets size={13} />} label="Delivery flow" value={<AnimatedValue value={totalFlow} unit="m3/h" />} hint={`today ${fmtNum(st.meters.reduce((a, m) => a + (v(d, volTag(m)) ?? 0), 0), 'm3')}`} />
        <Kpi icon={<Gauge size={13} />} label="Sump level" value={<AnimatedValue value={sump?.value ?? null} unit="m" />} hint={sump?.range_max ? `of ${sump.range_max} m` : 'no sump signal'} />
        <Kpi icon={<Zap size={13} />} label="Energy today" value={energyOk ? <AnimatedValue value={energy} unit="kWh" /> : '—'} tone={energyOk ? 'warn' : 'bad'} hint={energyOk ? (station !== null ? 'station meter' : 'pump energy meters') : `meter reads ${fmtNum(energy, 'kWh')}: implausible`} />
      </div>

      <SchematicFrame title={<>{st.name} pumping station</>} action={<Legend />}>
        <svg key={d} viewBox="0 0 1200 440" className="min-w-[960px]" role="img" aria-label={`${st.name} schematic`}>
          <text x={20} y={205} className="fill-slate-500 text-[11px] font-semibold">From WTP / upstream</text>
          <Pipe d="M20 215 H160" flowing={anyRun} />
          {sumpTag ? (
            <TankSym x={160} y={100} w={150} h={220} value={sump?.value ?? null} max={sump?.range_max ?? null} label="Sump" onClick={goDev} />
          ) : (
            <g><rect x={160} y={100} width={150} height={220} rx={8} fill="#f1f5f9" stroke={NAVY} strokeWidth={2.5} strokeDasharray="6 5" />
              <text x={235} y={214} textAnchor="middle" className="fill-slate-400 text-[11px]">no sump signal</text></g>
          )}

          {st.pumps.length > 0 ? (
            <>
              <Pipe d={`M310 300 H380 M380 ${top} V${Math.max(bot, 300)}`} flowing={anyRun} />
              {ys.map((y, i) => <Pipe key={y} d={`M380 ${y} H428 M472 ${y} H530`} flowing={states[i] === 'run'} full={anyRun} />)}
              <Pipe d={`M530 ${top} V${bot} M530 215 H640`} flowing={anyRun} />
              {ys.map((y, i) => (
                <PumpSym key={y} x={450} y={y} r={22} state={states[i]} label={`Pump ${st.pumps[i]}`}
                  sub={`${fmtNum(v(d, `P${st.pumps[i]}_TODAY_RUN_HOURS`), 'h')} today`} onClick={goDev} />
              ))}
            </>
          ) : (
            <>
              <Pipe d="M310 215 H640" flowing={anyRun} />
              <text x={470} y={195} textAnchor="middle" className="fill-slate-400 text-[11px]">pump signals not wired to telemetry</text>
            </>
          )}

          {/* header pressure */}
          {v(d, 'PT1') !== null && (
            <>
              <circle cx={584} cy={215} r={9} fill="#fff" stroke={NAVY} strokeWidth={2.5} />
              <line x1={584} y1={215} x2={590} y2={209} stroke="#ef4444" strokeWidth={2} />
              <Readout x={584} y={154} label="Pressure PT1" value={v(d, 'PT1')} unit="bar" w={96} onClick={goDev} />
            </>
          )}
          {v(d, 'PT2') !== null && <Readout x={584} y={236} label="Pressure PT2" value={v(d, 'PT2')} unit="bar" w={96} onClick={goDev} />}

          {/* delivery lines with meters */}
          {outs.map((y, i) => {
            const m = st.meters[i]
            const f = flows[i] ?? 0
            return (
              <g key={y}>
                <Pipe d={`M640 215 V${y} H1150`} flowing={f > 0} full={anyRun || f > 0} />
                {m !== undefined && (
                  <>
                    <MeterSym x={760} y={y} label={m ? `FM${m}` : 'FT'} onClick={goDev} />
                    <Readout x={880} y={y - 58} label={m ? `Flow FM${m}` : 'Flow'} value={flows[i]} unit="m3/h" w={120} onClick={goDev} />
                    <Readout x={1010} y={y - 58} label="Today volume" value={v(d, volTag(m))} unit="m3" w={120} onClick={goDev} />
                  </>
                )}
                <path d={`M1150 ${y - 12} L1172 ${y} L1150 ${y + 12} Z`} fill={f > 0 ? DEEP : '#94a3b8'} />
                <text x={1160} y={y + 30} textAnchor="middle" className="fill-slate-500 text-[10.5px]">{outs.length > 1 ? `Outlet ${i + 1}` : 'To GLBR'}</text>
              </g>
            )
          })}
        </svg>
      </SchematicFrame>

      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Pumps">
          {st.pumps.length ? (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {st.pumps.map((p, i) => (
                <div key={p} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[13px] font-semibold text-ink">Pump {p}</span>
                    <span className="rounded-full px-2 py-0.5 text-[10.5px] font-semibold" style={{ background: `${PUMP_COLOR[states[i]]}1f`, color: states[i] === 'none' ? '#64748b' : PUMP_COLOR[states[i]] }}>{PUMP_WORD[states[i]]}</span>
                  </div>
                  <dl className="mt-2 space-y-1 text-[12px]">
                    {[['Today', fmtNum(v(d, `P${p}_TODAY_RUN_HOURS`), 'h')], ['Run hours', fmtNum(v(d, `P${p}_RUN_HOURS`), 'h')], ['Energy today', fmtNum(v(d, `EM${p}_DAILY_KWH`), 'kWh')]].map(([k, val]) => (
                      <div key={k} className="flex justify-between"><dt className="text-slate-500">{k}</dt><dd className="font-semibold tabular-nums text-ink">{val}</dd></div>
                    ))}
                  </dl>
                </div>
              ))}
            </div>
          ) : <p className="text-sm text-slate-400">This station reports flow only.</p>}
        </Card>
        <Card title="Digital inputs">
          {digital.length ? (
            <div className="grid grid-cols-2 gap-2">
              {digital.map((r) => <Lamp key={r.tag_code} label={r.name || r.tag_code} on={r.value === null ? null : r.value > 0} />)}
            </div>
          ) : <p className="text-sm text-slate-400">No digital inputs on this device.</p>}
          <Link to={`/devices/${d}`} className="mt-4 inline-block text-[12px] font-medium text-water-600 hover:underline">Open device dashboard →</Link>
        </Card>
      </div>

      {trendTags.length > 0 && (
        <Card className="mt-5" title={`${st.name} · trends`}>
          <TrendFor key={d} device={d} selected={trendTags} />
        </Card>
      )}
    </>
  )
}

/** 24 h trend of the station's flow, sump level and pressure. */
function TrendFor({ device, selected }: { device: string; selected: string[] }) {
  const tags = useLoad(() => api.tags(device), device)
  return tags.data ? <MultiTrend deviceCode={device} tags={tags.data} selected={selected} height={300} /> : <Loading />
}
