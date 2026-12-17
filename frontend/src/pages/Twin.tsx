// Digital twin, stage 1: the whole scheme as one live model.
//  - Process view: source → treatment → pumping → storage → supply, with live symbols (spinning pumps,
//    filling tanks, moving water) and the volume moving between stages.
//  - Geo view: the same assets on the map with indicative links between stages.
//  - Click any asset: a side panel with every live reading, its alerts and a trend.
// Read-only: it shows state and never controls anything. Links are drawn by stage (nearest upstream
// asset on the map), not surveyed pipe routes; those replace them after the field survey (register 112, 159).
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { AlertTriangle, Building2, Droplets, ExternalLink, Factory, Gauge, Home, Loader2, Map as MapIcon, Network, Pause, Play, Radio, Waves, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { alerts, api, gis, type AlertRow, type LatestRow, type MapSite, type SiteRow } from '../api'
import { MultiTrend } from '../components/MultiTrend'
import { DEEP, NAVY, Pipe, WATER, useLatestIndex } from '../components/process'
import { Loading, Notice, PageHeader } from '../components/ui'
import { fmtNum, formatIST, timeAgo, useLoad } from '../hooks'
import { tr } from '../i18n'

// ------------------------------------------------------------------------------------------ model
type StageKey = 'source' | 'treat' | 'pump' | 'store' | 'supply'
const STAGES: { key: StageKey; title: string; types: string[] }[] = [
  { key: 'source', title: 'Source', types: ['intake'] },
  { key: 'treat', title: 'Treatment', types: ['wtp'] },
  { key: 'pump', title: 'Pumping', types: ['pump_house'] },
  { key: 'store', title: 'Storage', types: ['glbr', 'glsr', 'sump'] },
  { key: 'supply', title: 'Supply', types: ['trunk_main', 'branch_line', 'municipal_supply', 'bulk_industrial', 'housing', 'office'] },
]
type Fresh = 'live' | 'stale' | 'none'
type Sev = 'critical' | 'warning' | 'info'
type Asset = {
  site: SiteRow; stage: StageKey; rows: LatestRow[]; fresh: Fresh; last: number
  alerts: AlertRow[]; worst: Sev | null
  level: number | null; levelMax: number | null; levelPct: number | null; implausible: boolean
  flow: number | null; pumpsOn: number; pumps: number
}

const RANK: Record<Sev, number> = { critical: 3, warning: 2, info: 1 }
const SEV_COLOR: Record<Sev, string> = { critical: '#ef4444', warning: '#f59e0b', info: WATER }
const FRESH_COLOR: Record<Fresh, string> = { live: '#10b981', stale: '#f59e0b', none: '#94a3b8' }

function buildAssets(sites: SiteRow[], rows: LatestRow[], open: AlertRow[], asOf: number): Asset[] {
  const out: Asset[] = []
  for (const st of STAGES) {
    for (const site of sites.filter((s) => st.types.includes(s.site_type)).sort((a, b) => a.name.localeCompare(b.name))) {
      const own = rows.filter((r) => r.site_code === site.code)
      const lvl = own.find((r) => r.quantity === 'level' && /LEVEL/.test(r.tag_code) && r.value !== null)
      const flows = own.filter((r) => /FLOW_RATE$/.test(r.tag_code) && r.value !== null)
      const pumps = own.filter((r) => /^P\d_STATUS$/.test(r.tag_code))
      const last = own.map((r) => (r.ts ? Date.parse(r.ts) : 0)).reduce((a, b) => Math.max(a, b), 0)
      const al = open.filter((a) => a.status === 'active' && a.site_code === site.code)
      const levelMax = lvl?.range_max ?? null
      const level = lvl?.value ?? null
      const implausible = level !== null && levelMax !== null && level > levelMax * 1.2
      out.push({
        site, stage: st.key, rows: own, last,
        fresh: !last ? 'none' : asOf - last > 2 * 3600_000 ? 'stale' : 'live',
        alerts: al, worst: al.reduce<Sev | null>((w, a) => (!w || RANK[a.severity] > RANK[w] ? a.severity : w), null),
        level, levelMax, implausible,
        levelPct: level !== null && levelMax && !implausible ? Math.max(0, Math.min(1, level / levelMax)) : null,
        flow: flows.length ? flows.reduce((a, r) => a + (r.value ?? 0), 0) : null,
        pumpsOn: pumps.filter((r) => r.value).length, pumps: pumps.length,
      })
    }
  }
  return out
}

const sumFlow = (list: Asset[]) => list.filter((a) => a.fresh === 'live').reduce((s, a) => s + (a.flow ?? 0), 0)

// ------------------------------------------------------------------------------------------ symbols
const W = 236, H = 92, COL = 290, GAP = 108, TOP = 96, LEFT = 24

function TankIcon({ pct, bad }: { pct: number | null; bad: boolean }) {
  const h = 52, w = 38, fill = pct ?? 0
  const y = 4 + h * (1 - fill)
  return (
    <g>
      <rect x={0} y={4} width={w} height={h} rx={5} fill="#f1f5f9" stroke="#94a3b8" strokeWidth={1.5} />
      <clipPath id="tankclip"><rect x={0} y={4} width={w} height={h} rx={5} /></clipPath>
      {pct !== null && (
        <g clipPath="url(#tankclip)">
          <rect x={0} y={y} width={w} height={h} fill={pct < 0.15 ? '#f87171' : WATER} opacity={0.9} />
          <path className="svg-wave" d={`M-60 ${y} q7.5 -4 15 0 t15 0 t15 0 t15 0 t15 0 t15 0 t15 0 t15 0 t15 0 t15 0 V${y + 6} H-60Z`} fill="#fff" opacity={0.35} />
        </g>
      )}
      {bad && <text x={w / 2} y={36} textAnchor="middle" className="fill-violet-600 text-[18px] font-bold">?</text>}
    </g>
  )
}

function PumpIcon({ on, total }: { on: number; total: number }) {
  const running = on > 0
  return (
    <g transform="translate(19,30)">
      {running && <circle r={25} fill="#10b981" opacity={0.15} className="animate-pulse" />}
      <circle r={19} fill="#fff" stroke={running ? '#10b981' : '#94a3b8'} strokeWidth={3} />
      <g className={running ? 'impeller' : ''}>
        {[0, 120, 240].map((a) => <path key={a} d="M0 0 C 4 -6, 10 -8, 13 -4 C 8 -2, 4 0, 0 0Z" fill={running ? '#10b981' : '#94a3b8'} transform={`rotate(${a})`} />)}
      </g>
      <circle r={3} fill={NAVY} />
      <text y={36} textAnchor="middle" className="fill-slate-500 text-[9px] font-semibold">{on}/{total}</text>
    </g>
  )
}

function GlyphIcon({ stage, type, on }: { stage: StageKey; type: string; on: boolean }) {
  const c = on ? DEEP : '#94a3b8'
  const p = { x: 2, y: 10, size: 36, color: c, strokeWidth: 1.6 }
  if (stage === 'source') return <Waves {...p} />
  if (stage === 'treat') return <Factory {...p} />
  if (type === 'bulk_industrial') return <Building2 {...p} />
  if (type === 'housing' || type === 'municipal_supply') return <Home {...p} />
  if (type === 'office') return <Building2 {...p} />
  return <Droplets {...p} />
}

function AssetBox({ a, x, y, selected, onClick }: { a: Asset; x: number; y: number; selected: boolean; onClick: () => void }) {
  const dim = a.fresh !== 'live'
  const main = a.implausible ? `${fmtNum(a.level)} m`
    : a.pumps ? (a.flow !== null ? `${fmtNum(a.flow)} m³/h` : `${a.pumpsOn}/${a.pumps}`)
    : a.levelPct !== null ? `${fmtNum(a.level)} m` : a.flow !== null ? `${fmtNum(a.flow)} m³/h` : a.pumps ? `${a.pumpsOn}/${a.pumps}` : '—'
  const sub = a.implausible ? tr('check sensor')
    : a.pumps ? `${a.pumpsOn} ${tr('of')} ${a.pumps} ${tr('pumps on')}${a.levelPct !== null ? ` · ${tr('sump')} ${Math.round(a.levelPct * 100)}%` : ''}`
    : a.levelPct !== null ? `${Math.round(a.levelPct * 100)}% ${tr('full')}`
    : a.pumps ? `${a.pumpsOn} ${tr('of')} ${a.pumps} ${tr('pumps on')}` : a.fresh === 'live' ? tr('flow now') : ''
  return (
    <g transform={`translate(${x},${y})`} onClick={onClick} className="cursor-pointer">
      <title>{a.site.name}</title>
      {a.worst && <rect x={-5} y={-5} width={W + 10} height={H + 10} rx={14} fill="none" stroke={SEV_COLOR[a.worst]} strokeWidth={3} className={a.worst === 'critical' ? 'animate-pulse' : ''} />}
      <rect width={W} height={H} rx={11} fill={selected ? '#f0f9ff' : '#fff'} stroke={selected ? DEEP : '#cbd5e1'} strokeWidth={selected ? 2.5 : 1.2}
        style={{ filter: 'drop-shadow(0 2px 4px rgb(15 42 68 / 0.08))' }} />
      <g transform="translate(12,14)" opacity={dim ? 0.55 : 1}>
        {a.stage === 'store' || (a.stage !== 'pump' && a.levelPct !== null)
          ? <TankIcon pct={a.levelPct} bad={a.implausible} />
          : a.pumps ? <PumpIcon on={a.pumpsOn} total={a.pumps} />
          : <GlyphIcon stage={a.stage} type={a.site.site_type} on={a.fresh === 'live' && (a.flow ?? 0) > 0} />}
      </g>
      <circle cx={W - 14} cy={14} r={5} fill={FRESH_COLOR[a.fresh]} />
      <text x={64} y={24} className="fill-ink text-[12px] font-semibold">{a.site.name.length > 22 ? `${a.site.name.slice(0, 21)}…` : a.site.name}</text>
      <text x={64} y={52} fill={a.implausible ? '#7c3aed' : dim ? '#64748b' : DEEP} className="text-[19px] font-bold">{a.fresh === 'none' ? tr('no data') : main}</text>
      <text x={64} y={72} fill={a.implausible ? '#7c3aed' : a.fresh === 'stale' ? '#d97706' : '#64748b'} className="text-[10.5px]">
        {a.fresh === 'stale' ? `${tr('stale')} · ${timeAgo(new Date(a.last).toISOString())}` : sub}
      </text>
    </g>
  )
}

// ------------------------------------------------------------------------------------------ process view
function ProcessView({ assets, selected, onSelect }: { assets: Asset[]; selected: string | null; onSelect: (c: string) => void }) {
  const cols = STAGES.map((s) => assets.filter((a) => a.stage === s.key))
  const tallest = Math.max(...cols.map((c) => c.length), 1)
  const height = TOP + tallest * GAP + 10
  const width = LEFT * 2 + (STAGES.length - 1) * COL + W
  const yOf = (n: number, i: number) => TOP + ((tallest - n) * GAP) / 2 + i * GAP
  const head = (k: number): string => {
    const c = cols[k]
    if (STAGES[k].key === 'pump') return `${c.reduce((s, a) => s + a.pumpsOn, 0)}/${c.reduce((s, a) => s + a.pumps, 0)} ${tr('pumps on')}`
    if (STAGES[k].key === 'store') {
      const t = c.filter((a) => a.levelPct !== null)
      return t.length ? `${tr('avg')} ${Math.round((t.reduce((s, a) => s + (a.levelPct ?? 0), 0) / t.length) * 100)}% ${tr('full')}` : ''
    }
    return `${fmtNum(sumFlow(c))} m³/h`
  }
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="min-w-[1150px]" role="img" aria-label={tr('Digital twin')}>
      <defs>
        <linearGradient id="stagebg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#eff8fc" /><stop offset="1" stopColor="#ffffff" stopOpacity="0" /></linearGradient>
      </defs>
      {STAGES.map((s, k) => {
        const x = LEFT + k * COL
        return (
          <g key={s.key}>
            <rect x={x - 10} y={10} width={W + 20} height={height - 14} rx={16} fill="url(#stagebg)" />
            <text x={x + W / 2} y={38} textAnchor="middle" fill={NAVY} className="text-[12.5px] font-bold uppercase tracking-[0.2em]">{tr(s.title)}</text>
            <text x={x + W / 2} y={60} textAnchor="middle" fill={DEEP} className="text-[13px] font-semibold">{head(k)}</text>
          </g>
        )
      })}
      {cols.slice(0, -1).map((c, k) => {
        const next = cols[k + 1]
        if (!c.length || !next.length) return null
        const xr = LEFT + k * COL + W, xl = LEFT + (k + 1) * COL, bus = (xr + xl) / 2
        const ys = [...c.map((_, i) => yOf(c.length, i) + H / 2), ...next.map((_, i) => yOf(next.length, i) + H / 2)]
        const flowing = c.some((a) => a.fresh === 'live' && ((a.flow ?? 0) > 0 || a.pumpsOn > 0))
        return (
          <g key={k}>
            <Pipe d={`M${bus} ${Math.min(...ys)} V${Math.max(...ys)}`} flowing={flowing} w={8} />
            {c.map((a, i) => <Pipe key={`o${i}`} d={`M${xr} ${yOf(c.length, i) + H / 2} H${bus}`} flowing={flowing && a.fresh === 'live' && ((a.flow ?? 0) > 0 || a.pumpsOn > 0 || a.stage === 'store')} w={6} />)}
            {next.map((_, i) => <Pipe key={`i${i}`} d={`M${bus} ${yOf(next.length, i) + H / 2} H${xl}`} flowing={flowing} w={6} />)}
          </g>
        )
      })}
      {cols.map((c, k) => c.map((a, i) => (
        <AssetBox key={a.site.code} a={a} x={LEFT + k * COL} y={yOf(c.length, i)} selected={selected === a.site.code} onClick={() => onSelect(a.site.code)} />
      )))}
    </svg>
  )
}

// ------------------------------------------------------------------------------------------ geo view
function GeoView({ assets, onSelect }: { assets: Asset[]; onSelect: (c: string) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const geo = useLoad(gis.sites, 'twin-geo')
  const pos = useMemo(() => new Map((geo.data ?? []).filter((s): s is MapSite & { lat: number; lon: number } => s.lat != null && s.lon != null)
    .map((s) => [s.code, [s.lat, s.lon] as [number, number]])), [geo.data])

  const mapRef = useRef<L.Map | null>(null)
  const layer = useRef<L.LayerGroup | null>(null)
  useEffect(() => {
    if (!box.current || !pos.size) return
    const m = L.map(box.current, { zoomControl: true }).setView([14.95, 77.95], 10)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; OpenStreetMap contributors' }).addTo(m)
    mapRef.current = m
    layer.current = L.layerGroup().addTo(m)
    const pts = [...pos.values()]
    const fit = () => { m.invalidateSize(); if (pts.length) m.fitBounds(L.latLngBounds(pts), { padding: [50, 50], maxZoom: 13 }) }
    fit(); const t = setTimeout(fit, 250)
    return () => { clearTimeout(t); m.remove(); mapRef.current = null }
  }, [pos])

  useEffect(() => {
    const g = layer.current
    if (!g || !mapRef.current) return
    g.clearLayers()
    const placed = assets.filter((a) => pos.has(a.site.code))
    STAGES.forEach((s, k) => {
      if (!k) return
      const up = placed.filter((a) => a.stage === STAGES[k - 1].key)
      for (const a of placed.filter((x) => x.stage === s.key)) {
        const p = pos.get(a.site.code)!
        const near = up.map((u) => ({ u, d: (pos.get(u.site.code)![0] - p[0]) ** 2 + (pos.get(u.site.code)![1] - p[1]) ** 2 })).sort((x, y) => x.d - y.d)[0]
        if (!near) continue
        const flowing = near.u.fresh === 'live' && ((near.u.flow ?? 0) > 0 || near.u.pumpsOn > 0)
        L.polyline([pos.get(near.u.site.code)!, p], { color: '#94a3b8', weight: 7, opacity: 0.6 }).addTo(g)
        L.polyline([pos.get(near.u.site.code)!, p], { color: flowing ? WATER : '#cbd5e1', weight: 4, className: flowing ? 'pipe-water' : '' }).addTo(g)
      }
    })
    for (const a of placed) {
      const ring = a.worst ? SEV_COLOR[a.worst] : FRESH_COLOR[a.fresh]
      const val = a.implausible ? tr('check sensor') : a.levelPct !== null ? `${Math.round(a.levelPct * 100)}%` : a.pumps ? `${a.pumpsOn}/${a.pumps}` : a.flow !== null ? `${fmtNum(a.flow)}` : '—'
      L.circleMarker(pos.get(a.site.code)!, {
        radius: a.stage === 'treat' || a.stage === 'source' ? 11 : 8, color: ring, weight: 4, fillColor: '#fff', fillOpacity: 1,
        className: a.worst === 'critical' ? 'animate-pulse' : '',
      }).bindTooltip(`<b>${a.site.name}</b><br/>${val}`, { direction: 'top', offset: [0, -8] })
        .on('click', () => onSelect(a.site.code)).addTo(g)
    }
  }, [assets, pos, onSelect])

  if (geo.loading && !geo.data) return <Loading />
  return <div ref={box} className="h-[620px] w-full rounded-lg" />
}

// ------------------------------------------------------------------------------------------ side panel
function AssetPanel({ a, onClose }: { a: Asset; onClose: () => void }) {
  const device = a.rows[0]?.device_code
  const numeric = a.rows.filter((r) => r.kind !== 'digital' && r.value !== null)
  const pick = (re: RegExp) => numeric.find((r) => re.test(r.tag_code))?.tag_code
  const first = pick(/LEVEL/) ?? pick(/FLOW_RATE$/) ?? pick(/PRESSURE|PT\d/) ?? numeric[0]?.tag_code
  const devRows = a.rows.filter((r) => r.device_code === device)
  return (
    <aside className="fixed inset-y-0 right-0 z-[70] flex w-[440px] max-w-full animate-fade-up flex-col border-l border-slate-200 bg-white shadow-2xl">
      <div className="flex items-start justify-between gap-3 bg-gradient-to-br from-navy to-water-600 px-5 py-4 text-white">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-widest text-water-200">{tr(STAGES.find((s) => s.key === a.stage)!.title)}</p>
          <h2 className="text-lg font-semibold">{a.site.name}</h2>
          <p className="text-[12px] text-sky-100/80">
            <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: FRESH_COLOR[a.fresh] }} />
            {a.last ? `${tr('Last reading')} ${formatIST(new Date(a.last).toISOString())}` : tr('No data')}
          </p>
        </div>
        <button type="button" onClick={onClose} title={tr('Close')} className="rounded-full p-1.5 text-white/80 hover:bg-white/15"><X size={18} /></button>
      </div>
      <div className="flex-1 space-y-5 overflow-y-auto p-5">
        {a.implausible && (
          <div className="flex gap-2 rounded-lg bg-violet-50 p-3 text-[12.5px] text-violet-800">
            <AlertTriangle size={16} className="mt-0.5 shrink-0" />
            {tr('Level reads')} {fmtNum(a.level)} m, {tr('above the tank height of')} {fmtNum(a.levelMax)} m. {tr('Probably a sensor or unit problem: check with Mirrant before trusting it.')}
          </div>
        )}
        {a.alerts.length > 0 && (
          <section>
            <h3 className="mb-2 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">{tr('Active alerts')} ({a.alerts.length})</h3>
            <div className="space-y-2">
              {a.alerts.map((al) => (
                <div key={al.id} className="rounded-lg border-l-4 bg-slate-50 p-2.5 text-[12.5px]" style={{ borderColor: SEV_COLOR[al.severity] }}>
                  <p className="font-semibold text-ink">{al.rule_name}</p>
                  <p className="text-slate-600" data-notranslate>{al.message}</p>
                </div>
              ))}
            </div>
          </section>
        )}
        <section>
          <h3 className="mb-2 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">{tr('Live readings')}</h3>
          <div className="grid grid-cols-2 gap-2">
            {a.rows.filter((r) => r.value !== null).slice(0, 16).map((r) => (
              <div key={`${r.device_code}${r.tag_code}`} className="rounded-lg border border-slate-100 bg-slate-50/60 px-3 py-2">
                <p className="truncate text-[11px] text-slate-500" title={r.name}>{r.name}</p>
                <p className="text-[15px] font-semibold tabular-nums text-ink">
                  {r.kind === 'digital' ? (r.value ? tr('ON') : tr('OFF')) : fmtNum(r.value)} <span className="text-[11px] font-normal text-slate-400">{r.kind === 'digital' ? '' : r.unit}</span>
                </p>
              </div>
            ))}
          </div>
        </section>
        {device && first && (
          <section>
            <h3 className="mb-2 text-[11.5px] font-semibold uppercase tracking-wider text-slate-500">{tr('Trend')}</h3>
            <MultiTrend key={`${device}${first}`} deviceCode={device} tags={devRows.map((r) => ({ code: r.tag_code, name: r.name, unit: r.unit, kind: r.kind, quantity: r.quantity, range_min: r.range_min, range_max: r.range_max, last_value: r.value, last_ts: r.ts } as never))} selected={[first]} height={220} />
          </section>
        )}
      </div>
      <div className="flex gap-2 border-t border-slate-100 p-4">
        <Link to={`/sites/${a.site.code}`} className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-center text-[13px] font-semibold text-ink hover:border-water-400">{tr('Open site')}</Link>
        {device && <Link to={`/devices/${device}`} className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-navy px-3 py-2 text-[13px] font-semibold text-white hover:bg-water-600">{tr('Open device')} <ExternalLink size={13} /></Link>}
      </div>
    </aside>
  )
}

// ------------------------------------------------------------------------------------------ page
function Stat({ icon, label, value, tone = 'text-water-600' }: { icon: ReactNode; label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <span className="rounded-lg bg-water-50 p-2 text-water-600">{icon}</span>
      <div><p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{tr(label)}</p><p className={`text-xl font-semibold tabular-nums ${tone}`}>{value}</p></div>
    </div>
  )
}

const STEP_MS = [15 * 60_000, 60 * 60_000, 3 * 3600_000]
const STEP_LABEL = ['15 min', '1 hour', '3 hours']

/** Time slider over the last 7 days: drag to any moment, or play it forward step by step. */
function Replay({ start, end, value, loading, playing, step, setStep, onChange, onPlay, onLive }: {
  start: number; end: number; value: number | null; loading: boolean; playing: boolean; step: number
  setStep: (s: number) => void; onChange: (v: number) => void; onPlay: () => void; onLive: () => void
}) {
  const live = value === null
  const v = value ?? end
  const days = Array.from({ length: 8 }, (_, i) => start + i * 86400_000)
  return (
    <div className={`mb-5 rounded-xl border px-5 py-3.5 shadow-sm transition ${live ? 'border-slate-200 bg-white' : 'border-amber-300 bg-amber-50/60'}`}>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={onPlay} title={tr(playing ? 'Pause' : 'Play')}
          className="flex h-10 w-10 items-center justify-center rounded-full bg-navy text-white shadow hover:bg-water-600">
          {playing ? <Pause size={18} /> : <Play size={18} className="ml-0.5" />}
        </button>
        <div className="min-w-[180px]">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{tr(live ? 'Showing live' : 'Replay · showing')}</p>
          <p className={`text-[15px] font-semibold ${live ? 'text-emerald-700' : 'text-amber-800'}`}>
            {formatIST(new Date(v).toISOString())} {loading && <Loader2 size={14} className="ml-1 inline animate-spin" />}
          </p>
        </div>
        <div className="min-w-[280px] flex-1">
          <input type="range" min={start} max={end} step={15 * 60_000} value={v} onChange={(e) => onChange(Number(e.target.value))}
            className="w-full accent-[#005A9C]" aria-label={tr('Replay time')} />
          <div className="flex justify-between text-[10.5px] text-slate-400">
            {days.map((d) => <span key={d}>{new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', timeZone: 'Asia/Kolkata' })}</span>)}
          </div>
        </div>
        <label className="text-[11.5px] text-slate-500">{tr('Step')}
          <select value={step} onChange={(e) => setStep(Number(e.target.value))} className="ml-1.5 rounded-md border border-slate-200 bg-white px-2 py-1 text-[12.5px]">
            {STEP_MS.map((s, i) => <option key={s} value={s}>{tr(STEP_LABEL[i])}</option>)}
          </select>
        </label>
        <button type="button" onClick={onLive} disabled={live}
          className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-[12.5px] font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-40">
          <Radio size={14} /> {tr('Back to live')}
        </button>
      </div>
      {!live && <p className="mt-2 text-[11.5px] text-amber-800">{tr('Replay shows the last reading of each sensor at that moment. Alerts are hidden in replay.')}</p>}
    </div>
  )
}

export function Twin() {
  const Lx = useLatestIndex()
  const sites = useLoad(api.sites, 'sites', 60_000)
  const open = useLoad(() => alerts.list('open'), 'twin-alerts', 60_000)
  const [view, setView] = useState<'process' | 'geo'>('process')
  const [sel, setSel] = useState<string | null>(null)

  const liveAsOf = Lx.rows.map((r) => (r.ts ? Date.parse(r.ts) : 0)).reduce((a, b) => Math.max(a, b), 0)
  // replay: null = live; otherwise the moment shown (ms). Slider moves `pending`; it loads after a short pause.
  const [at, setAt] = useState<number | null>(null)
  const [pending, setPending] = useState<number | null>(null)
  const [playing, setPlaying] = useState(false)
  const [step, setStep] = useState(STEP_MS[1])
  useEffect(() => { const t = setTimeout(() => setAt(pending), 250); return () => clearTimeout(t) }, [pending])
  useEffect(() => {
    if (!playing || at === null) return
    const t = setTimeout(() => {
      const next = at + step
      if (next >= liveAsOf) { setPlaying(false); setPending(null) } else setPending(next)
    }, 1400)
    return () => clearTimeout(t)
  }, [playing, at, step, liveAsOf])
  const past = useLoad(() => (at === null ? Promise.resolve(null) : api.latestAt(new Date(at).toISOString())), `at-${at}`)
  const replay = at !== null
  const lastPast = useRef<LatestRow[] | null>(null)
  if (past.data) lastPast.current = past.data
  const rows = replay ? past.data ?? lastPast.current ?? [] : Lx.rows
  const asOf = replay ? at : liveAsOf
  const assets = useMemo(() => buildAssets(sites.data ?? [], rows, replay ? [] : open.data ?? [], asOf), [sites.data, rows, open.data, asOf, replay])
  const onSelect = useMemo(() => (c: string) => setSel(c), [])

  if ((Lx.loading && !Lx.rows.length) || (sites.loading && !sites.data)) return <Loading />
  if (Lx.error || sites.error) return <Notice kind="error">{Lx.error ?? sites.error}</Notice>

  const by = (k: StageKey) => assets.filter((a) => a.stage === k)
  const produced = sumFlow(by('treat'))
  const delivered = sumFlow(by('supply'))
  const pumpsOn = assets.reduce((s, a) => s + a.pumpsOn, 0), pumps = assets.reduce((s, a) => s + a.pumps, 0)
  const tanks = by('store').filter((a) => a.levelPct !== null)
  const avgFill = tanks.length ? Math.round((tanks.reduce((s, a) => s + (a.levelPct ?? 0), 0) / tanks.length) * 100) : null
  const live = assets.filter((a) => a.fresh === 'live').length

  const attention = [
    ...assets.filter((a) => a.worst === 'critical').map((a) => ({ a, why: a.alerts[0]?.rule_name ?? tr('Critical alert'), tone: 'bg-red-500' })),
    ...tanks.filter((a) => (a.levelPct ?? 1) < 0.15).map((a) => ({ a, why: `${tr('Tank at')} ${Math.round((a.levelPct ?? 0) * 100)}%`, tone: 'bg-red-400' })),
    ...assets.filter((a) => a.implausible).map((a) => ({ a, why: `${tr('Level')} ${fmtNum(a.level)} m: ${tr('check sensor')}`, tone: 'bg-violet-500' })),
    ...assets.filter((a) => a.fresh !== 'live').map((a) => ({ a, why: a.fresh === 'none' ? tr('No data') : tr('Reading older than 2 hours'), tone: 'bg-amber-500' })),
  ]
  const picked = assets.find((a) => a.site.code === sel) ?? null

  return (
    <>
      <PageHeader title="Digital twin"
        subtitle={<>{tr('The whole scheme as one live model, from source to supply. Click any asset for its live readings.')}{asOf > 0 && <> · {tr('as of')} <b className="font-medium text-ink">{formatIST(new Date(asOf).toISOString())}</b></>}</>}>
        <div className="inline-flex rounded-lg bg-slate-100 p-1">
          {([['process', 'Process view', <Network size={15} key="n" />], ['geo', 'Map view', <MapIcon size={15} key="m" />]] as const).map(([k, label, icon]) => (
            <button key={k} type="button" onClick={() => setView(k)}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-semibold transition ${view === k ? 'bg-white text-navy shadow' : 'text-slate-500 hover:text-ink'}`}>{icon}{tr(label)}</button>
          ))}
        </div>
      </PageHeader>

      <Replay start={liveAsOf - 7 * 86400_000} end={liveAsOf} value={pending} loading={replay && past.loading}
        playing={playing} step={step} setStep={setStep}
        onChange={(v) => { setPlaying(false); setPending(v) }}
        onPlay={() => { if (pending === null) setPending(liveAsOf - 86400_000); setPlaying(!playing) }}
        onLive={() => { setPlaying(false); setPending(null) }} />

      <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <Stat icon={<Factory size={18} />} label="WTP output now" value={<>{fmtNum(produced)} <span className="text-[12px] text-slate-400">m³/h</span></>} />
        <Stat icon={<Home size={18} />} label="Metered supply now" value={<>{fmtNum(delivered)} <span className="text-[12px] text-slate-400">m³/h</span></>} />
        <Stat icon={<Gauge size={18} />} label="Pumps running" value={`${pumpsOn}/${pumps}`} />
        <Stat icon={<Droplets size={18} />} label="Average tank fill" value={avgFill === null ? '—' : `${avgFill}%`} tone={avgFill !== null && avgFill < 25 ? 'text-red-600' : 'text-water-600'} />
        <Stat icon={<Network size={18} />} label="Assets reporting" value={`${live}/${assets.length}`} />
      </div>

      <div className="grid gap-5 min-[1800px]:grid-cols-[1fr_300px]">
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3 text-[11.5px] text-slate-500">
            <span className="flex items-center gap-2 font-semibold uppercase tracking-wider text-ink"><span className="h-3.5 w-1 rounded bg-water-400" />{tr(view === 'process' ? 'Scheme flow · live' : 'Scheme on the map · live')}</span>
            <span className="flex flex-wrap gap-x-4 gap-y-1">
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-emerald-500" />{tr('Reporting')}</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-amber-500" />{tr('Stale')}</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-slate-400" />{tr('No data')}</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-4 rounded border-2 border-red-500" />{tr('Active alert')}</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-violet-500" />{tr('Check sensor')}</span>
              <span className="flex items-center gap-1.5"><span className="pipe-flow h-2 w-6 animate-flow rounded bg-water-400" />{tr('Water moving')}</span>
            </span>
          </div>
          {view === 'process'
            ? <div className="overflow-x-auto bg-[radial-gradient(circle,#e2e8f0_1px,transparent_1px)] [background-size:22px_22px] p-3"><ProcessView assets={assets} selected={sel} onSelect={onSelect} /></div>
            : <div className="p-3"><GeoView assets={assets} onSelect={onSelect} /></div>}
        </div>

        <aside className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 flex items-center gap-2 text-[12px] font-semibold uppercase tracking-wider text-ink"><AlertTriangle size={14} className="text-amber-500" />{tr('Needs attention')} <span className="text-slate-400">({attention.length})</span></h3>
          {attention.length === 0 ? <p className="text-[12.5px] text-slate-400">{tr('Everything looks normal.')}</p> : (
            <ul className="max-h-[560px] space-y-1.5 overflow-y-auto pr-1">
              {attention.map(({ a, why, tone }, i) => (
                <li key={`${a.site.code}${i}`}>
                  <button type="button" onClick={() => setSel(a.site.code)} className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-slate-50">
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${tone}`} />
                    <span><span className="block text-[12.5px] font-medium text-ink">{a.site.name}</span><span className="text-[11.5px] text-slate-500">{why}</span></span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>

      <p className="mt-3 text-[11.5px] text-slate-400">{tr('Monitoring only: nothing here controls pumps or valves. Links are drawn by stage, not surveyed pipe routes; those replace them after the field survey.')}</p>
      {picked && createPortal(<AssetPanel a={picked} onClose={() => setSel(null)} />, document.body)}
    </>
  )
}
