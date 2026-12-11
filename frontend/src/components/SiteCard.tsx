import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { LatestRow, SiteRow } from '../api'
import { fmtNum, freshness, outOfRange, SITE_TYPE_LABEL, timeAgo } from '../hooks'
import { FreshDot, Tank } from './ui'

function valueOf(rows: LatestRow[], code: string) {
  return rows.find((r) => r.tag_code === code && r.value !== null)
}

function Metric({ label, row, unit }: { label: string; row?: LatestRow; unit?: string | null }) {
  const bad = row ? outOfRange(row.value, row.range_min, row.range_max) : false
  return (
    <div className="flex items-baseline justify-between gap-3 text-[13px]">
      <span className="text-slate-500">{label}</span>
      <span className={`font-semibold tabular-nums ${bad ? 'text-red-600' : 'text-ink'}`}>
        {row ? fmtNum(row.value, unit ?? row.unit) : '—'}
        {bad && <span className="ml-1 text-[10px] font-bold uppercase">!</span>}
      </span>
    </div>
  )
}

/** Live summary card for one site: freshness, tank level, pumps, flow, water quality. */
export function SiteCard({ site, rows, issues = 0 }: { site: SiteRow; rows: LatestRow[]; issues?: number }) {
  const f = freshness(site.last_data_at)
  const level = valueOf(rows, 'LEVEL') ?? valueOf(rows, 'SUMP_LEVEL')
  const pumps = rows.filter((r) => /^P\d_STATUS$/.test(r.tag_code) && r.value !== null)
  const running = pumps.filter((r) => r.value).length
  const flowRows = rows.filter((r) => /^(FM\d_)?FLOW_RATE$/.test(r.tag_code) && r.value !== null)
  const flow = flowRows.length ? flowRows.reduce((a, r) => a + (r.value ?? 0), 0) : null
  const today = valueOf(rows, 'DAILY_VOLUME')
  const pressure = valueOf(rows, 'PT1')
  const isTank = site.site_type === 'glbr' || site.site_type === 'glsr'

  return (
    <Link
      to={`/sites/${site.code}`}
      className="group flex flex-col rounded-xl border border-slate-200 bg-white p-4 transition hover:-translate-y-0.5 hover:border-water-500/40 hover:shadow-lg hover:shadow-water-500/5"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate font-medium text-ink group-hover:text-water-700">{site.name}</div>
          <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-400">
            <FreshDot f={f} />
            <span>{f === 'none' ? 'no data yet' : timeAgo(site.last_data_at)}</span>
            <span>·</span>
            <span>{SITE_TYPE_LABEL[site.site_type]}</span>
          </div>
        </div>
        {level && isTank ? (
          <Tank value={level.value} max={level.range_max} warn={outOfRange(level.value, level.range_min, level.range_max)} />
        ) : (
          <ChevronRight size={16} className="mt-1 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-water-500" />
        )}
      </div>

      <div className="mt-3 space-y-1">
        {level && <Metric label={level.tag_code === 'LEVEL' ? 'Level' : 'Sump level'} row={level} />}
        {pressure && <Metric label="Pressure" row={pressure} />}
        {pumps.length > 0 && (
          <div className="flex items-center justify-between text-[13px]">
            <span className="text-slate-500">Pumps</span>
            <span className="flex items-center gap-1">
              {pumps.map((p) => (
                <span key={p.tag_code} title={`${p.tag_code}: ${p.value ? 'running' : 'stopped'}`} className={`h-2.5 w-2.5 rounded-full ${p.value ? 'bg-emerald-500' : 'bg-slate-300'}`} />
              ))}
              <span className="ml-1 font-semibold tabular-nums">{running}/{pumps.length}</span>
            </span>
          </div>
        )}
        {flow !== null && <Metric label="Flow" row={{ ...flowRows[0], value: flow, range_max: null, range_min: null }} unit="m3/h" />}
        {today && <Metric label="Today" row={today} />}
        {site.site_type === 'wtp' && (
          <>
            <Metric label="Chlorine" row={valueOf(rows, 'CHLORINE')} />
            <Metric label="pH" row={valueOf(rows, 'PH')} unit="" />
            <Metric label="Turbidity" row={valueOf(rows, 'TURBIDITY')} />
          </>
        )}
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2.5 text-[11px] text-slate-400">
        <span>
          {site.device_count} device{site.device_count === 1 ? '' : 's'} · {site.tag_count} tags
        </span>
        {issues > 0 && <span className="rounded-full bg-amber-50 px-2 py-0.5 font-semibold text-amber-700">{issues} issue{issues === 1 ? '' : 's'}</span>}
      </div>
    </Link>
  )
}
