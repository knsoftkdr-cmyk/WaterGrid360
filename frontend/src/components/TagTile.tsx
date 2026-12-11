import type { TagRow } from '../api'
import { fmtNum, freshness, outOfRange, timeAgo } from '../hooks'
import { FreshDot, Tank } from './ui'

export function TagTile({ tag, selected, onSelect }: { tag: TagRow; selected: boolean; onSelect: () => void }) {
  const v = tag.last_value
  const bad = outOfRange(v, tag.range_min, tag.range_max)
  const f = freshness(tag.last_ts)
  const isState = tag.kind === 'state' || tag.kind === 'digital'

  return (
    <button
      type="button"
      onClick={onSelect}
      className={`group flex min-h-[104px] flex-col justify-between rounded-xl border bg-white p-4 text-left transition hover:-translate-y-0.5 hover:shadow-md ${
        selected ? 'border-water-500 ring-2 ring-water-500/20' : bad ? 'border-red-200' : 'border-slate-200'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="text-[13px] font-medium leading-snug text-slate-600">{tag.name}</div>
        <FreshDot f={f} pulse={false} />
      </div>
      <div className="mt-2 flex items-end justify-between gap-3">
        {isState ? (
          v === null ? (
            <span className="text-2xl font-semibold text-slate-300">—</span>
          ) : (
            <span className={`inline-flex items-center gap-2 rounded-lg px-3 py-1 text-sm font-bold tracking-wide ${v ? 'bg-emerald-500 text-white' : 'bg-slate-200 text-slate-600'}`}>
              <span className={`h-2 w-2 rounded-full ${v ? 'bg-white' : 'bg-slate-400'}`} />
              {v ? (tag.kind === 'state' ? 'RUNNING' : 'ON') : tag.kind === 'state' ? 'STOPPED' : 'OFF'}
            </span>
          )
        ) : (
          <div className={`text-2xl font-semibold tabular-nums ${bad ? 'text-red-600' : 'text-ink'}`}>
            {fmtNum(v)}
            {tag.unit && <span className="ml-1 text-sm font-medium text-slate-400">{tag.unit}</span>}
          </div>
        )}
        {tag.quantity === 'level' && <Tank value={v} max={tag.range_max} warn={bad} />}
      </div>
      <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
        <span>{timeAgo(tag.last_ts)}</span>
        {bad && <span className="font-semibold text-red-600">outside expected range</span>}
      </div>
    </button>
  )
}
