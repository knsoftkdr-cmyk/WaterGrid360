import { History } from 'lucide-react'
import { useState } from 'react'
import { agents, type Replay } from '../api'
import { formatIST } from '../hooks'
import { tr } from '../i18n'
import { Card, Notice } from './ui'

/** Historical scenario replay: what today's alert rules would have raised on past readings. */
export function ReplayCard() {
  const [data, setData] = useState<Replay | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const run = async (days: number) => {
    setBusy(true)
    setErr('')
    try {
      setData(await agents.replay(days))
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Replay failed')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card className="mt-6" title={<><History size={14} /> {tr('Historical scenario replay')}</>}>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-[12.5px]">
        {[7, 30].map((d) => (
          <button key={d} type="button" disabled={busy} onClick={() => run(d)}
            className="rounded-md border border-slate-200 px-3 py-1 text-ink disabled:opacity-50">Replay last {d} days</button>
        ))}
        {busy && <span className="text-slate-500">Replaying…</span>}
      </div>
      {err && <Notice kind="error">{err}</Notice>}
      {data && (
        <>
          <p className="mb-2 text-[13px] text-ink">{data.total} times a rule would have raised, {formatIST(data.from)} to {formatIST(data.to)}</p>
          <p className="mb-2 text-[12px] text-slate-500">{data.rules.map((r) => `${r.rule}: ${r.count}`).join(' · ')}</p>
          <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto text-[12.5px]">
            {data.episodes.map((e, i) => (
              <li key={i} className="flex flex-wrap gap-x-3 py-1.5">
                <b className="font-semibold text-ink">{e.site}</b>
                <span className="text-slate-600">{e.rule} · {e.tag}</span>
                <span className="ml-auto text-slate-500">{formatIST(e.start)} · {e.hours} h{e.end ? '' : ' (still on)'} · worst {Number(e.worst.toFixed(2))}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-slate-400">Uses today’s limits on past readings. Daily energy rules are not replayed. Nothing is saved.</p>
        </>
      )}
    </Card>
  )
}
