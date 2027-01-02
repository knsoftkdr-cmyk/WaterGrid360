import { FilterOps } from '../components/FilterOps'
import { QualityCard, TreatmentCard } from '../components/AiCards'
import { Activity, ArrowRight, Droplets, FlaskConical, Gauge, Zap } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Laboratory } from '../components/Laboratory'
import { Chlorination } from '../components/Chlorination'
import { FieldTesting } from '../components/FieldTesting'
import { api } from '../api'
import { MultiTrend } from '../components/MultiTrend'
import { DEEP, Legend, MeterSym, NAVY, Pipe, PumpSym, pumpState, PUMP_COLOR, PUMP_WORD, Readout, SchematicFrame, TankSym, useLatestIndex, WATER } from '../components/process'
import { Card, Kpi, Loading, Notice, PageHeader } from '../components/ui'
import { AnimatedValue } from '../components/widgets'
import { fmtNum, formatIST, outOfRange, useLoad } from '../hooks'

// Devices of the Balappakona 37 MLD plant and its intake (Mirrant IDs in the comments).
const INTAKE = 'DEV-MA263FM_G2' // Intake well: sump level, 3 raw water pumps, 2 flowmeters
const PLANT = 'DEV-MA263FM_C2' // WTP: backwash tank, clear water sump, CWPH pumps 1–5, outlet meter
const CW_ANALYSER = 'DEV-MA262FM_D1' // treated water pH / turbidity / chlorine
const RAW_ANALYSER = 'DEV-MA262FM_AM1' // raw water turbidity / pH
const INLET = ['DEV-MA262FM_AM2', 'DEV-MA262FM_AM3'] // raw water inlet meters
const CWPH_PUMPS = [1, 2, 3, 4, 5]
const PUMP_X = [1090, 990, 890, 790, 690]

export function Wtp() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'plant'
  return (
    <>
      <div role="tablist" className="mb-4 flex gap-1 border-b border-slate-200">
        {[['plant', 'Plant'], ['lab', 'Laboratory testing'], ['field', 'Field testing']].map(([key, label]) => (
          <button key={key} role="tab" type="button" aria-selected={tab === key} onClick={() => setParams(key === 'plant' ? {} : { tab: key })}
            className={`min-h-11 px-4 text-sm font-semibold ${tab === key ? 'border-b-2 border-navy text-navy' : 'text-slate-500'}`}>{label}</button>
        ))}
      </div>
      {tab === 'lab' ? <Laboratory /> : tab === 'field' ? <FieldTesting /> : <Plant />}
    </>
  )
}

function Plant() {
  const L = useLatestIndex()
  const nav = useNavigate()
  const go = (d: string) => () => nav(`/devices/${d}`)
  const plantTags = useLoad(() => api.tags(PLANT), PLANT)

  if (L.loading && !L.rows.length) return <Loading />
  if (L.error) return <Notice kind="error">{L.error}</Notice>

  const v = L.val
  const intake = [1, 2, 3].map((n) => pumpState(v, INTAKE, n))
  const cw = CWPH_PUMPS.map((n) => pumpState(v, PLANT, n))
  const intakeFlow = (v(INTAKE, 'FM1_FLOW_RATE') ?? 0) + (v(INTAKE, 'FM2_FLOW_RATE') ?? 0)
  const inletFlow = INLET.reduce((a, d) => a + (v(d, 'FLOW_RATE') ?? 0), 0)
  const rawOn = intake.includes('run') || intakeFlow > 0 || inletFlow > 0
  const cwFlow = v(PLANT, 'FM1_FLOW_RATE')
  const cwOn = cw.includes('run') || (cwFlow ?? 0) > 0
  const energy = CWPH_PUMPS.reduce((a, n) => a + (v(PLANT, `EM${n}_DAILY_KWH`) ?? 0), 0)
  const cl = L.row(CW_ANALYSER, 'CHLORINE')
  const clBad = cl ? outOfRange(cl.value, cl.range_min, cl.range_max) : false
  const rawTurb = v(RAW_ANALYSER, 'TURBIDITY')
  const cwTurb = v(CW_ANALYSER, 'TURBIDITY')
  const removal = rawTurb && cwTurb !== null && rawTurb > 0 ? Math.max(0, (1 - cwTurb / rawTurb) * 100) : null
  const max = (d: string, t: string, dflt: number) => L.row(d, t)?.range_max ?? dflt
  const asOf = L.row(PLANT, 'FM1_FLOW_RATE')?.ts ?? null

  return (
    <>
      <PageHeader
        title="Water Treatment Plant · 37 MLD Balappakona"
        subtitle={<>Intake well → treatment → clear water pump house{asOf && <> · as of <b className="font-medium text-ink">{formatIST(asOf)}</b></>}</>}
      >
        <Link to="/ips" className="inline-flex items-center gap-1.5 rounded-lg bg-water-400 px-3 py-2 text-[13px] font-semibold text-navy shadow-sm transition hover:bg-water-500">
          Pumping stations <ArrowRight size={14} />
        </Link>
      </PageHeader>


      <div className="mb-5 grid grid-cols-2 gap-4 md:grid-cols-3 2xl:grid-cols-6">
        <Kpi icon={<Droplets size={13} />} label="Raw water in" value={<AnimatedValue value={intakeFlow || inletFlow} unit="m3/h" />} hint="intake well meters" />
        <Kpi icon={<Droplets size={13} />} label="Clear water out" value={<AnimatedValue value={cwFlow} unit="m3/h" />} hint={`today ${fmtNum(v(PLANT, 'FM1_TODAY_VOLUME'), 'm3')}`} />
        <Kpi icon={<Activity size={13} />} label="CWPH pumps" value={`${cw.filter((s) => s === 'run').length} / ${cw.length}`} tone={cwOn ? 'good' : 'warn'} hint={`intake ${intake.filter((s) => s === 'run').length} / 3 running`} />
        <Kpi icon={<FlaskConical size={13} />} label="Turbidity removal" value={removal === null ? '—' : <AnimatedValue value={removal} unit="%" />} tone="good" hint={`${fmtNum(rawTurb, 'NTU')} raw → ${fmtNum(cwTurb, 'NTU')} treated`} />
        <Kpi icon={<Gauge size={13} />} label="Residual chlorine" value={<AnimatedValue value={cl?.value ?? null} unit="mg/L" />} tone={clBad ? 'bad' : 'good'} hint={clBad ? 'outside range: check analyser' : 'clear water'} />
        <Kpi icon={<Zap size={13} />} label="Energy today" value={<AnimatedValue value={energy} unit="kWh" />} tone="warn" hint="CWPH energy meters 1–5" />
      </div>

      <SchematicFrame title="Process flow" action={<Legend />}>
        <svg viewBox="0 0 1400 620" className="min-w-[1100px]" role="img" aria-label="WTP process schematic">
          {/* section captions */}
          {[[30, 'RAW WATER'], [500, 'TREATMENT'], [1200, 'QUALITY & STORAGE']].map(([x, t]) => (
            <text key={t} x={x} y={28} className="fill-slate-400 text-[11px] font-bold tracking-[0.2em]">{t}</text>
          ))}
          <text x={560} y={600} className="fill-slate-400 text-[11px] font-bold tracking-[0.2em]">CLEAR WATER PUMP HOUSE</text>

          {/* ---- intake well and raw water pumps ---- */}
          <Pipe d="M150 225 H178 M178 85 V235" flowing={rawOn} />
          {[85, 160, 235].map((y) => <Pipe key={y} d={`M178 ${y} H190 M228 ${y} H245`} flowing={intake[[85, 160, 235].indexOf(y)] === 'run'} />)}
          <Pipe d="M245 85 V235" flowing={rawOn} />
          <Pipe d="M245 160 H426" flowing={rawOn} />
          <TankSym x={30} y={70} w={120} h={180} value={v(INTAKE, 'INTAKE_SUMP_LEVEL')} max={max(INTAKE, 'INTAKE_SUMP_LEVEL', 10)} label="Intake well" onClick={go(INTAKE)} />
          {[85, 160, 235].map((y, i) => (
            <PumpSym key={y} x={209} y={y} r={17} state={intake[i]} label={`P${i + 1}`} sub={fmtNum(v(INTAKE, `P${i + 1}_PRESSURE`), 'bar')} onClick={go(INTAKE)} />
          ))}
          <Readout x={340} y={104} label="Intake flow" value={intakeFlow} unit="m3/h" w={118} onClick={go(INTAKE)} />
          <text x={340} y={190} textAnchor="middle" className="fill-slate-400 text-[10px]">raw water rising main</text>

          {/* ---- inlet meters and raw analyser ---- */}
          <Pipe d="M454 160 H484 V96 H505" flowing={rawOn} />
          <MeterSym x={440} y={160} onClick={go(INLET[0])} />
          <Readout x={440} y={190} label="Inlet meters" value={inletFlow} unit="m3/h" w={112} onClick={go(INLET[0])} />
          <Readout x={440} y={236} label="Raw turbidity" value={rawTurb} unit="NTU" w={112} onClick={go(RAW_ANALYSER)} />
          <Readout x={440} y={282} label="Raw pH" value={v(RAW_ANALYSER, 'PH')} unit="pH" w={112} onClick={go(RAW_ANALYSER)} />

          {/* ---- cascade aerator ---- */}
          <g onClick={go(PLANT)} className="cursor-pointer">
            <path d="M505 100 h24 v28 h24 v28 h24 v28 h24 v30" fill="none" stroke={NAVY} strokeWidth={3} />
            <path d="M505 96 h24 v28 h24 v28 h24 v28 h24 v26" fill="none" stroke={rawOn ? WATER : '#e2e8f0'} strokeWidth={5} />
            {rawOn && <path d="M505 96 h24 v28 h24 v28 h24 v28 h24 v26" fill="none" stroke="#fff" strokeWidth={2} className="pipe-water" />}
            <text x={553} y={250} textAnchor="middle" className="fill-ink text-[11.5px] font-semibold">Cascade aerator</text>
          </g>
          <Pipe d="M601 214 V230 H625" flowing={rawOn} w={7} />

          {/* ---- flash mixer ---- */}
          <g onClick={go(PLANT)} className="cursor-pointer">
            <rect x={625} y={150} width={70} height={95} rx={6} fill={rawOn ? '#d4f1fa' : '#f1f5f9'} stroke={NAVY} strokeWidth={2.5} />
            <line x1={660} y1={132} x2={660} y2={225} stroke={NAVY} strokeWidth={3} />
            <rect x={651} y={122} width={18} height={12} rx={2} fill={NAVY} />
            <g transform="translate(660 222)">
              <rect x={-22} y={-3} width={44} height={6} rx={3} fill={DEEP}>
                {rawOn && <animateTransform attributeName="transform" type="scale" values="1 1;0.12 1;1 1" dur="0.7s" repeatCount="indefinite" />}
              </rect>
            </g>
            <text x={660} y={265} textAnchor="middle" className="fill-ink text-[11.5px] font-semibold">Flash mixer</text>
          </g>
          <Pipe d="M695 200 H738" flowing={rawOn} w={7} />

          {/* ---- clariflocculator ---- */}
          <g onClick={go(PLANT)} className="cursor-pointer">
            <defs>
              <radialGradient id="clari" cx="50%" cy="50%" r="50%">
                <stop offset="0" stopColor="#e0f5fb" />
                <stop offset="1" stopColor={rawOn ? WATER : '#e2e8f0'} />
              </radialGradient>
            </defs>
            <circle cx={800} cy={190} r={62} fill="url(#clari)" stroke={NAVY} strokeWidth={3} />
            <circle cx={800} cy={190} r={22} fill="#fff" fillOpacity={0.6} stroke={NAVY} strokeWidth={1.5} strokeDasharray="4 3" />
            <g>
              {rawOn && <animateTransform attributeName="transform" type="rotate" from="0 800 190" to="360 800 190" dur="9s" repeatCount="indefinite" />}
              <line x1={800} y1={190} x2={858} y2={190} stroke={NAVY} strokeWidth={4} strokeLinecap="round" />
              <circle cx={858} cy={190} r={4} fill={NAVY} />
            </g>
            <circle cx={800} cy={190} r={5} fill={NAVY} />
            <text x={800} y={272} textAnchor="middle" className="fill-ink text-[11.5px] font-semibold">Clariflocculator</text>
          </g>
          <Pipe d="M862 190 H912" flowing={rawOn} w={7} />

          {/* ---- rapid sand filters + backwash tank ---- */}
          <g onClick={go(PLANT)} className="cursor-pointer">
            {[912, 968, 1024].map((x) => (
              <g key={x}>
                <rect x={x} y={125} width={48} height={110} rx={4} fill="#f8fafc" stroke={NAVY} strokeWidth={2.5} />
                <rect x={x + 2} y={130} width={44} height={42} fill={rawOn ? '#bfe9f7' : '#eef2f6'} />
                <rect x={x + 2} y={172} width={44} height={38} fill="#ead9a8" />
                <rect x={x + 2} y={210} width={44} height={22} fill="#b9a98a" />
                {rawOn && [10, 24, 38].map((dx, i) => (
                  <circle key={dx} cx={x + dx} cy={150} r={2} fill={DEEP}>
                    <animate attributeName="cy" values="140;205" dur="1.6s" begin={`${i * 0.5}s`} repeatCount="indefinite" />
                    <animate attributeName="opacity" values="1;0" dur="1.6s" begin={`${i * 0.5}s`} repeatCount="indefinite" />
                  </circle>
                ))}
              </g>
            ))}
            <text x={995} y={112} textAnchor="middle" className="fill-ink text-[11.5px] font-semibold">Rapid sand filters</text>
          </g>
          <Pipe d="M936 242 V252 H1048 V242 M992 242 V252 M1048 252 H1180" flowing={rawOn} w={6} />
          <TankSym x={950} y={300} w={90} h={60} value={v(PLANT, 'BACKWASH_LEVEL')} max={max(PLANT, 'BACKWASH_LEVEL', 8)} label="Backwash tank" onClick={go(PLANT)} />
          <path d="M995 300 V258" stroke={NAVY} strokeWidth={2} strokeDasharray="5 4" fill="none" />

          {/* ---- chlorination ---- */}
          <g onClick={go(CW_ANALYSER)} className="cursor-pointer">
            <rect x={1092} y={150} width={36} height={58} rx={16} fill="#ecfdf5" stroke="#10b981" strokeWidth={2.5} />
            <text x={1110} y={184} textAnchor="middle" className="fill-emerald-700 text-[11px] font-bold">Cl₂</text>
            <path d="M1110 208 V250" stroke="#10b981" strokeWidth={2.5} fill="none" className={rawOn ? 'pipe-water' : undefined} />
            <text x={1110} y={140} textAnchor="middle" className="fill-ink text-[11.5px] font-semibold">Chlorination</text>
          </g>

          {/* ---- clear water analyser ---- */}
          <Readout x={1300} y={56} label="Treated turbidity" value={cwTurb} unit="NTU" w={150} onClick={go(CW_ANALYSER)} />
          <Readout x={1300} y={100} label="Treated pH" value={v(CW_ANALYSER, 'PH')} unit="pH" w={150} onClick={go(CW_ANALYSER)} />
          <Readout x={1300} y={144} label="Residual chlorine" value={cl?.value ?? null} unit="mg/L" w={150} tone={clBad ? 'bad' : 'good'} onClick={go(CW_ANALYSER)} />

          {/* ---- clear water sump ---- */}
          <Pipe d="M1180 252 V430 H1210" flowing={rawOn} />
          <TankSym x={1210} y={400} w={160} h={180} value={v(PLANT, 'CWPH_SUMP_LEVEL')} max={max(PLANT, 'CWPH_SUMP_LEVEL', 8)} label="Clear water sump" onClick={go(PLANT)} />

          {/* ---- CWPH pumps ---- */}
          <Pipe d="M1210 560 H650" flowing={cwOn} />
          {PUMP_X.map((x, i) => (
            <Pipe key={x} d={`M${x - 40} 560 V480 H${x - 20} M${x} 460 V420`} flowing={cw[i] === 'run'} full={cwOn || cw[i] === 'run'} />
          ))}
          <Pipe d="M1090 420 H60" flowing={cwOn} />
          {PUMP_X.map((x, i) => (
            <PumpSym key={x} x={x} y={480} state={cw[i]} label={`Pump ${i + 1}`} sub={`${fmtNum(v(PLANT, `P${i + 1}_TODAY_RUN_HOURS`), 'h')} today`} onClick={go(PLANT)} />
          ))}
          <Readout x={600} y={356} label="Header pressure" value={v(PLANT, 'CWPH_PRESSURE')} unit="bar" w={120} onClick={go(PLANT)} />
          <circle cx={600} cy={420} r={9} fill="#fff" stroke={NAVY} strokeWidth={2.5} />
          <line x1={600} y1={420} x2={605} y2={414} stroke="#ef4444" strokeWidth={2} />
          <MeterSym x={470} y={420} onClick={go(PLANT)} />
          <Readout x={470} y={444} label="Outlet flow" value={cwFlow} unit="m3/h" w={120} onClick={go(PLANT)} />
          <Readout x={340} y={444} label="Today volume" value={v(PLANT, 'FM1_TODAY_VOLUME')} unit="m3" w={120} onClick={go(PLANT)} />
          <Link to="/ips">
            <path d="M60 408 L40 420 L60 432 Z" fill={cwOn ? DEEP : '#94a3b8'} />
            <text x={70} y={400} className="fill-water-600 text-[12px] font-semibold hover:underline">To pumping stations & GLBRs →</text>
          </Link>
        </svg>
      </SchematicFrame>

      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Clear water pump house · pumps">
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]">
              <thead>
                <tr className="border-b border-slate-200 text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <th className="py-2 pr-3 font-semibold">Pump</th><th className="py-2 pr-3 font-semibold">Status</th>
                  <th className="py-2 pr-3 text-right font-semibold">Today</th><th className="py-2 pr-3 text-right font-semibold">Run hours</th>
                  <th className="py-2 pr-3 text-right font-semibold">Energy today</th><th className="py-2 text-right font-semibold">This month</th>
                </tr>
              </thead>
              <tbody>
                {CWPH_PUMPS.map((n, i) => (
                  <tr key={n} className="border-b border-slate-100 last:border-0 hover:bg-slate-50">
                    <td className="py-2.5 pr-3 font-semibold text-ink">Pump {n}</td>
                    <td className="py-2.5 pr-3">
                      <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold" style={{ background: `${PUMP_COLOR[cw[i]]}1f`, color: cw[i] === 'none' ? '#64748b' : PUMP_COLOR[cw[i]] }}>
                        <span className={`h-1.5 w-1.5 rounded-full ${cw[i] === 'run' ? 'animate-pulse' : ''}`} style={{ background: PUMP_COLOR[cw[i]] }} />{PUMP_WORD[cw[i]]}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right tabular-nums">{fmtNum(v(PLANT, `P${n}_TODAY_RUN_HOURS`), 'h')}</td>
                    <td className="py-2.5 pr-3 text-right tabular-nums">{fmtNum(v(PLANT, `P${n}_RUN_HOURS`), 'h')}</td>
                    <td className="py-2.5 pr-3 text-right tabular-nums">{fmtNum(v(PLANT, `EM${n}_DAILY_KWH`), 'kWh')}</td>
                    <td className="py-2.5 text-right tabular-nums">{fmtNum(v(PLANT, `EM${n}_MONTHLY_KWH`), 'kWh')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <Card title="Raw vs treated water">
          {([
            ['Turbidity', rawTurb, cwTurb, 'NTU', 10],
            ['pH', v(RAW_ANALYSER, 'PH'), v(CW_ANALYSER, 'PH'), 'pH', 14],
          ] as const).map(([name, raw, treated, unit, top]) => (
            <div key={name} className="mb-4 last:mb-0">
              <div className="mb-1.5 text-[12px] font-semibold text-slate-600">{name}</div>
              {[['Raw', raw, '#94a3b8'], ['Treated', treated, WATER]].map(([k, val, color]) => (
                <div key={k as string} className="mb-1 flex items-center gap-2 text-[12px]">
                  <span className="w-14 text-slate-500">{k}</span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                    <div className="h-full rounded-full transition-[width] duration-1000" style={{ width: `${Math.min(100, ((val as number | null) ?? 0) / top * 100)}%`, background: color as string }} />
                  </div>
                  <span className="w-20 text-right font-semibold tabular-nums text-ink">{fmtNum(val as number | null, unit)}</span>
                </div>
              ))}
            </div>
          ))}
          <p className="mt-3 border-t border-slate-100 pt-3 text-[11px] text-slate-400">Raw: raw water analyser · Treated: clear water analyser.</p>
        </Card>
      </div>

      <TreatmentCard />

      <QualityCard />

      <Chlorination site="WTP-BALAPPAKONA" />

      <FilterOps site="WTP-BALAPPAKONA" />

      <Card className="mt-5" title="Plant trends">
        {plantTags.data
          ? <MultiTrend deviceCode={PLANT} tags={plantTags.data} selected={['FM1_FLOW_RATE', 'CWPH_SUMP_LEVEL']} height={300} />
          : <Loading />}
      </Card>
    </>
  )
}
