import { AccuracyCard } from '../components/AccuracyCard'
import { ShadowCard } from '../components/ShadowCard'
import { ForecastCard } from '../components/ForecastCard'
import { ReplayCard } from '../components/ReplayCard'
import { AlertTriangle, BarChart3, Download, Droplets, Gauge, Info, Zap } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { analytics, type BalanceVerdict, type Figure, type Operations, type StationAnalytics } from '../api'
import { DistributionCard, EnergyCard, LeakageCard, PressureCard } from '../components/AiCards'
import { Card, Kpi, Loading, Notice, PageHeader } from '../components/ui'
import { useLoad } from '../hooks'
import { AnomalyCard } from '../components/AnomalyCard'

// Fixed categorical order (validated: CVD-safe, labelled + table so identity is never colour alone).
const SERIES = ['#005A9C', '#E07B39', '#2BA88F']
const n0 = (v: number) => v.toLocaleString('en-IN', { maximumFractionDigits: 0 })
const dayLabel = (d: string) => new Date(`${d}T00:00:00+05:30`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' })

function sum(xs: (number | null | undefined)[]) {
  const v = xs.filter((x): x is number => typeof x === 'number')
  return v.length ? v.reduce((a, b) => a + b, 0) : null
}

/** A number with its provenance: hover shows method, coverage and any reason it is missing. */
function Val({ f, unit, digits = 0 }: { f: Figure | null; unit?: string; digits?: number }) {
  if (!f) return <span className="text-slate-300">—</span>
  const tip = `${f.method} · readings cover ${Math.round(f.coverage * 100)}% of the day${f.note ? ` · ${f.note}` : ''}`
  if (f.value === null) {
    return <span title={tip} className="inline-flex cursor-help items-center gap-1 text-amber-600"><AlertTriangle size={12} />n/a</span>
  }
  return (
    <span title={tip} className={`cursor-help tabular-nums ${f.coverage < 0.8 ? 'text-slate-400' : ''}`}>
      {f.value.toLocaleString('en-IN', { maximumFractionDigits: digits })}{unit && <span className="ml-0.5 text-[10px] text-slate-400">{unit}</span>}
    </span>
  )
}

export function Analytics() {
  const [days, setDays] = useState(7)
  const res = useLoad(() => analytics.operations(days), days)
  const d = res.data
  const [dl, setDl] = useState<string | null>(null)
  const report = async () => {
    setDl('busy')
    try {
      await analytics.report(days)
      setDl(null)
    } catch (e) {
      setDl((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Operations analytics"
        subtitle="Energy per m³, pumping hours, pump runtime, bulk supply, water balance and reservoir levels per day. Real readings only; every figure shows how it was calculated.">
        <button type="button" onClick={report} disabled={dl === 'busy'}
          className="mr-2 inline-flex items-center gap-1.5 rounded-lg bg-navy px-3 py-2 text-[13px] font-medium text-white shadow-sm hover:bg-navy/90 disabled:opacity-60">
          <Download size={15} />{dl === 'busy' ? 'Preparing…' : 'Excel report'}
        </button>
        <div className="flex rounded-lg bg-white p-1 shadow-sm ring-1 ring-slate-200">
          {[7, 14, 30].map((n) => (
            <button key={n} type="button" onClick={() => setDays(n)}
              className={`rounded-md px-3 py-1.5 text-[13px] font-medium transition ${days === n ? 'bg-navy text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
              {n} days
            </button>
          ))}
        </div>
      </PageHeader>
      {res.error && <Notice kind="error">{res.error}</Notice>}
      {dl && dl !== 'busy' && <Notice kind="error">{dl}</Notice>}
      {!d ? <Loading /> : <Body d={d} />}
    </>
  )
}

function Body({ d }: { d: Operations }) {
  const real = d.stations.filter((s) => s.has_real_data)
  const left = d.stations.filter((s) => !s.has_real_data)
  const metered = real.filter((s) => s.days.some((x) => x.kwh_per_m3.value !== null))

  // Headline: energy and water only from days where both were measured, so the ratio is honest.
  let e = 0, v = 0
  for (const s of real) for (const x of s.days) if (x.kwh_per_m3.value !== null) { e += x.energy_kwh!.value!; v += x.volume_m3!.value! }
  const energyAll = sum(real.flatMap((s) => s.days.map((x) => x.energy_kwh?.value)))
  const delivery = d.bulk.filter((b) => b.site_type !== 'wtp')
  const bulkAll = sum(delivery.flatMap((b) => b.days.map((x) => x.m3)))

  const findings: ReactNode[] = []
  for (const s of real) {
    const zeroFlow = s.days.filter((x) => x.kwh_per_m3.note?.includes('flow meter read zero')).length
    if (zeroFlow) findings.push(<><b>{s.site_name}</b>: used power on {zeroFlow} day(s) but its flow meter read zero. kWh/m³ cannot be calculated until the meter is checked.</>)
    const noEnergy = s.days.filter((x) => x.kwh_per_m3.note?.includes('energy meter did not move')).length
    if (noEnergy) findings.push(<><b>{s.site_name}</b>: water flowed on {noEnergy} day(s) while the energy meter did not move.</>)
  }
  for (const b of d.balance.boundaries) {
    const bad = b.days.filter((x) => x.verdict === 'meter_anomaly').length
    if (bad) findings.push(<><b>Water balance, {b.name}</b>: a meter read zero on {bad} day(s) while the other side moved water, so the difference cannot be measured on those days.</>)
  }
  for (const r of d.reservoirs) if (r.note) findings.push(<><b>{r.site_name}</b> level: {r.note.toLowerCase()}.</>)
  if (left.length) findings.push(<>No real energy data for <b>{left.map((s) => s.site_name).join(', ')}</b> (only sample readings); left out of totals.</>)

  const chartData = d.stations[0]?.days.map((x, i) => {
    const row: Record<string, string | number | null> = { day: dayLabel(x.day) }
    for (const s of metered) row[s.site_name] = s.days[i].kwh_per_m3.value
    return row
  }) ?? []

  return (
    <div className="space-y-5">
      <p className="text-[12px] text-slate-500">
        {dayLabel(d.window.first_day)} – {dayLabel(d.window.last_day)} (complete IST days up to the last reading). Hover any number to see the method and coverage; grey numbers cover less than {Math.round(d.rules.min_coverage * 100)}% of the day.
      </p>

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Kpi icon={<Gauge size={18} />} label="Energy per m³" value={v > 0 ? `${(e / v).toFixed(2)} kWh/m³` : 'n/a'} hint={`${metered.length} station(s) with both meters working`} />
        <Kpi icon={<Zap size={18} />} label="Energy used" value={energyAll === null ? 'n/a' : `${n0(energyAll)} kWh`} hint={`${real.length} pump stations with real meters`} />
        <Kpi icon={<Droplets size={18} />} label="Water pumped (metered)" value={v > 0 ? `${n0(v)} m³` : 'n/a'} hint="only days where energy and flow were both measured" />
        <Kpi icon={<BarChart3 size={18} />} label="Bulk meters, sum" value={bulkAll === null ? 'n/a' : `${n0(bulkAll)} m³`} hint={`${delivery.length} downstream meters; may count water twice where meters are in series`} />
      </div>

      {findings.length > 0 && (
        <Card title="What the data says">
          <ul className="space-y-1.5 text-[13px] text-slate-700">
            {findings.map((f, i) => <li key={i} className="flex gap-2"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber-500" /><span>{f}</span></li>)}
          </ul>
        </Card>
      )}

      <div className="grid gap-5 xl:grid-cols-5">
        <Card title="Energy per m³ by day" className="xl:col-span-3">
          {metered.length === 0 ? <p className="text-sm text-slate-500">No station has both energy and flow readings in this window.</p> : (
            <div className="h-72">
              <ResponsiveContainer>
                <BarChart data={chartData} barGap={2} margin={{ top: 8, right: 8, left: -8, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="#eef2f6" />
                  <XAxis dataKey="day" tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} unit="" width={44} />
                  <Tooltip cursor={{ fill: '#f1f5f9' }} formatter={(val) => (val === null || val === undefined ? 'n/a' : `${Number(val).toFixed(2)} kWh/m³`)} />
                  <Legend wrapperStyle={{ fontSize: 12 }} iconType="circle" />
                  {metered.map((s, i) => <Bar key={s.site_code} dataKey={s.site_name} fill={SERIES[i % SERIES.length]} radius={[4, 4, 0, 0]} maxBarSize={22} />)}
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          <p className="mt-2 text-[11px] text-slate-400">kWh/m³ = the day's station energy ÷ the day's pumped volume. Lower is better. Missing bars are days with no pumping or a faulty meter.</p>
        </Card>

        <Card title="Water balance" className="xl:col-span-2">
          <Balance d={d} />
        </Card>
      </div>

      <EnergyCard />
      <DistributionCard />
      <LeakageCard />
      <PressureCard />
      <ForecastCard />
      <AccuracyCard />
      <ShadowCard />
      <ReplayCard />
      <Card title="Pump stations, day by day">
        <StationTable stations={real} />
      </Card>

      <AnomalyCard />

      <div className="grid gap-5 xl:grid-cols-2">
        <Card title="Pump runtime (hours per day)"><Runtime stations={real} /></Card>
        <Card title="Reservoir and sump levels (m)"><Levels d={d} /></Card>
      </div>

      <Card title="Bulk supply by meter (m³ per day)"><Bulk d={d} /></Card>

      <p className="flex items-start gap-1.5 text-[11px] text-slate-400">
        <Info size={12} className="mt-0.5 shrink-0" />
        Left out: {d.rules.excluded_quality_bits} readings. Nothing is estimated or filled in; a missing figure means the meter did not measure it.
      </p>
    </div>
  )
}

function StationTable({ stations }: { stations: StationAnalytics[] }) {
  const daysList = stations[0]?.days.map((x) => x.day) ?? []
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12.5px]">
        <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
          <tr><th className="py-2 pr-3">Station</th><th className="pr-3">Measure</th>{daysList.map((x) => <th key={x} className="px-2 text-right">{dayLabel(x)}</th>)}</tr>
        </thead>
        <tbody>
          {stations.map((s) => (
            [
              ['Energy', (i: number) => <Val f={s.days[i].energy_kwh} unit="kWh" />, s.energy_source],
              ['Water', (i: number) => <Val f={s.days[i].volume_m3} unit="m³" />, s.volume_source],
              ['kWh/m³', (i: number) => <Val f={s.days[i].kwh_per_m3} digits={2} />, null],
              ['Pumping h', (i: number) => s.days[i].pumping_hours ?? <span className="text-slate-300">—</span>, 'hours with more than 5 kWh used'],
            ].map(([label, cell, src], r) => (
              <tr key={`${s.site_code}-${label}`} className={r === 0 ? 'border-t border-slate-200' : ''}>
                <td className="py-1.5 pr-3 font-medium text-ink">{r === 0 ? s.site_name : ''}</td>
                <td className="pr-3 text-slate-500" title={(src as string | null) ?? undefined}>{label as string}</td>
                {daysList.map((x, i) => <td key={x} className="px-2 text-right">{(cell as (i: number) => ReactNode)(i)}</td>)}
              </tr>
            ))
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Runtime({ stations }: { stations: StationAnalytics[] }) {
  const rows = stations.flatMap((s) => s.pumps.map((p) => ({ s, p })))
  if (!rows.length) return <p className="text-sm text-slate-500">No run-hour readings.</p>
  const daysList = stations[0].days.map((x) => x.day)
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead className="text-[11px] text-slate-500"><tr><th className="py-1.5 text-left">Pump</th>{daysList.map((x) => <th key={x} className="px-1 text-center font-medium">{dayLabel(x)}</th>)}</tr></thead>
        <tbody>
          {rows.map(({ s, p }) => (
            <tr key={`${s.site_code}-${p}`}>
              <td className="whitespace-nowrap py-1 pr-2 text-slate-600">{s.site_name.replace(' Pump House', '')} · {p}</td>
              {s.days.map((x) => {
                const r = x.pumps.find((q) => q.pump === p)
                const share = r ? Math.min(1, r.hours / 24) : 0
                return (
                  <td key={x.day} className="p-0.5">
                    <div title={r ? `${r.hours} h run, ${r.starts} start(s)` : 'no reading'}
                      className="flex h-8 cursor-help items-center justify-center rounded text-[11px] tabular-nums"
                      style={{ background: r ? `rgba(0,90,156,${0.08 + share * 0.85})` : '#f8fafc', color: share > 0.35 ? '#fff' : '#334155' }}>
                      {r ? (r.hours ? r.hours.toFixed(1) : '0') : '—'}
                    </div>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[11px] text-slate-400">Darker = longer running. Hover for starts (counted from hourly run-hour values).</p>
    </div>
  )
}

const VERDICT: Record<BalanceVerdict, { label: string; cls: string }> = {
  balanced: { label: 'Balanced', cls: 'bg-emerald-50 text-emerald-700' },
  difference: { label: 'Difference', cls: 'bg-amber-50 text-amber-700' },
  gain: { label: 'Gain', cls: 'bg-violet-50 text-violet-700' },
  meter_anomaly: { label: 'Meter fault', cls: 'bg-red-50 text-red-700' },
  not_measurable: { label: 'No reading', cls: 'bg-slate-100 text-slate-500' },
  no_flow: { label: 'No flow', cls: 'bg-slate-100 text-slate-500' },
  incomplete_boundary: { label: 'Not all metered', cls: 'bg-sky-50 text-sky-700' },
}

/** Water balance engine (blueprint task 10): one table per boundary, from source to consumer. */
function Balance({ d }: { d: Operations }) {
  const b = d.balance
  return (
    <div className="space-y-5 text-[12.5px]">
      {b.boundaries.map((x) => (
        <div key={x.code}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-semibold text-ink">{x.name} <span className="font-normal text-slate-500">· {x.from} → {x.to}</span></p>
            <p className="text-[11px] text-slate-500">
              {x.summary.difference_m3 === null ? 'not measurable in this period' : <>difference <b className="tabular-nums text-ink">{n0(x.summary.difference_m3)} m³</b> ({x.summary.difference_pct} %) over {x.summary.days_measured} of {x.summary.days} days</>}
            </p>
          </div>
          <div className="mt-1 overflow-x-auto">
            <table className="w-full">
              <thead className="text-[10.5px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-1 text-left">Day</th><th className="text-right">In m³</th><th className="text-right">Out m³</th><th className="text-right">Difference</th><th className="pl-3 text-left">Result</th></tr>
              </thead>
              <tbody>
                {x.days.map((y) => (
                  <tr key={y.day} className="border-t border-slate-100">
                    <td className="py-1">{dayLabel(y.day)}</td>
                    <td className="text-right tabular-nums">{y.inflow_m3 === null ? '—' : n0(y.inflow_m3)}</td>
                    <td className="text-right tabular-nums">{y.outflow_m3 === null ? '—' : n0(y.outflow_m3)}</td>
                    <td className="text-right tabular-nums">{y.difference_m3 === null ? '—' : `${n0(y.difference_m3)} (${y.difference_pct} %)`}</td>
                    <td className="pl-3"><span title={y.reason} className={`cursor-help rounded px-1.5 py-0.5 text-[11px] font-medium ${VERDICT[y.verdict].cls}`}>{VERDICT[y.verdict].label}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-1 text-[11px] text-slate-500"><b>In:</b> {x.inflow} · <b>Out:</b> {x.outflow} · <b>Storage:</b> {x.storage}</p>
          {x.note && <p className="text-[11px] text-slate-400">{x.note}</p>}
        </div>
      ))}
      <p className="flex items-start gap-1 text-[11px] text-amber-700"><AlertTriangle size={12} className="mt-0.5 shrink-0" />{b.boundaries[0]?.verified_note} The {b.tolerance_pct} % meter tolerance is provisional. A difference is unexplained water, not a measured loss. Hover a result for the reason.</p>
    </div>
  )
}

function Levels({ d }: { d: Operations }) {
  const daysList = d.reservoirs[0]?.days.map((x) => x.day) ?? []
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead className="text-[11px] text-slate-500"><tr><th className="py-1.5 text-left">Site</th>{daysList.map((x) => <th key={x} className="px-1 text-center font-medium">{dayLabel(x)}</th>)}</tr></thead>
        <tbody>
          {d.reservoirs.map((r) => (
            <tr key={r.site_code} className="border-t border-slate-100">
              <td className="whitespace-nowrap py-1.5 pr-2 text-slate-600" title={r.note ?? undefined}>
                {r.site_name.replace(' Pump House', ' sump')}{r.note && <AlertTriangle size={11} className="ml-1 inline text-amber-500" />}
              </td>
              {r.days.map((x) => (
                <td key={x.day} className="whitespace-nowrap px-1 text-center text-[11px] tabular-nums" title={x.readings ? `min ${x.min} · avg ${x.avg} · max ${x.max} m (${x.readings} readings)` : 'no readings'}>
                  {x.readings ? <span className="cursor-help">{x.min}–{x.max}</span> : <span className="text-slate-300">—</span>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[11px] text-slate-400">Daily minimum–maximum level. Hover for the average and reading count.</p>
    </div>
  )
}

function Bulk({ d }: { d: Operations }) {
  const meters = d.bulk.filter((b) => b.site_type !== 'wtp')
  const daysList = meters[0]?.days.map((x) => x.day) ?? []
  const totals = daysList.map((_, i) => sum(meters.map((b) => b.days[i].m3)))
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12.5px]">
        <thead className="text-[11px] uppercase tracking-wide text-slate-500"><tr><th className="py-1.5 text-left">Meter</th>{daysList.map((x) => <th key={x} className="px-2 text-right">{dayLabel(x)}</th>)}</tr></thead>
        <tbody>
          {meters.map((b) => (
            <tr key={b.site_code} className="border-t border-slate-100">
              <td className="py-1.5 pr-2 text-slate-700">{b.site_name}</td>
              {b.days.map((x) => <td key={x.day} className="px-2 text-right tabular-nums">{x.m3 === null ? <span className="text-slate-300">—</span> : n0(x.m3)}</td>)}
            </tr>
          ))}
          <tr className="border-t-2 border-slate-200 font-semibold text-navy">
            <td className="py-1.5">Total</td>
            {totals.map((t, i) => <td key={i} className="px-2 text-right tabular-nums">{t === null ? '—' : n0(t)}</td>)}
          </tr>
        </tbody>
      </table>
      <p className="mt-2 text-[11px] text-slate-400">Daily totals as reported by each downstream Mirrant meter (WTP inlet is in the water balance). "—" means no total for that day. The total adds every meter; where meters sit in series (e.g. trunk main then a branch) the same water is counted twice until the network topology is confirmed.</p>
    </div>
  )
}
