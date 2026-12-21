import { Bell, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { alerts, type AlertRow } from '../api'
import { timeAgo } from '../hooks'
import { tr } from '../i18n'

const KEY = 'wg.alertToastsClosed'
const REMIND_MS = 30 * 60 * 1000 // a closed alert that is still active pops up again after 30 minutes
const POLL_MS = 60 * 1000
const MAX_SHOWN = 3

const closedMap = (): Record<string, number> => {
  try { return JSON.parse(sessionStorage.getItem(KEY) ?? '{}') } catch { return {} }
}

let audio: AudioContext | null = null
const beep = () => {
  try {
    audio = audio ?? new AudioContext()
    const ctx = audio
    if (ctx.state === 'suspended') void ctx.resume()
    const t0 = ctx.currentTime
    ;[0, 0.35, 0.7].forEach((d) => {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'square'
      osc.frequency.value = 880
      gain.gain.setValueAtTime(0.15, t0 + d)
      gain.gain.setValueAtTime(0, t0 + d + 0.2)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(t0 + d)
      osc.stop(t0 + d + 0.25)
    })
  } catch { /* the browser may block sound until the page is clicked */ }
}
/** Pop-ups at the side for active alerts after login; X closes one, it returns later only if still active. */
export function AlertToasts() {
  const [list, setList] = useState<AlertRow[]>([])
  const [closed, setClosed] = useState(closedMap)
  const [, tick] = useState(0)

  const seen = useRef<Set<string> | null>(null)

  useEffect(() => {
    let alive = true
    const load = () => alerts.list('open').then((r) => {
      if (!alive) return
      const active = r.filter((a) => a.status === 'active')
      if (seen.current && active.some((a) => !seen.current!.has(a.id) && a.severity !== 'info')) setTimeout(beep, 2500)
      seen.current = new Set(active.map((a) => a.id))
      setList(active)
    }).catch(() => {})
    load()
    const t = setInterval(() => { load(); tick((n) => n + 1) }, POLL_MS)
    return () => { alive = false; clearInterval(t) }
  }, [])

  const close = (id: string) => {
    const next = { ...closed, [id]: Date.now() }
    sessionStorage.setItem(KEY, JSON.stringify(next))
    setClosed(next)
  }
  const closeAll = (ids: string[]) => {
    const next = { ...closed }
    ids.forEach((id) => { next[id] = Date.now() })
    sessionStorage.setItem(KEY, JSON.stringify(next))
    setClosed(next)
  }

  const order = { critical: 0, warning: 1, info: 2 } as const
  const open = list
    .filter((a) => !closed[a.id] || Date.now() - closed[a.id] > REMIND_MS)
    .sort((a, b) => order[a.severity] - order[b.severity] || b.raised_at.localeCompare(a.raised_at))
  if (!open.length) return null
  const shown = open.slice(0, MAX_SHOWN)

  return (
    <div className="pointer-events-none fixed right-4 top-24 z-40 flex w-[340px] max-w-[calc(100vw-2rem)] flex-col gap-2.5">
      {shown.map((a) => {
        const crit = a.severity === 'critical'
        return (
          <div key={a.id} role="alert"
            className={`pointer-events-auto animate-fade-up overflow-hidden rounded-lg border-l-4 bg-white shadow-xl ring-1 ring-slate-200 ${crit ? 'border-red-500' : a.severity === 'warning' ? 'border-amber-500' : 'border-water-500'}`}>
            <div className="flex items-start gap-3 p-3.5">
              <span className={`mt-0.5 rounded-full p-1.5 ${crit ? 'bg-red-50 text-red-600' : a.severity === 'warning' ? 'bg-amber-50 text-amber-600' : 'bg-water-50 text-water-600'}`}><Bell size={15} /></span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className={`text-[10.5px] font-bold uppercase tracking-wide ${crit ? 'text-red-600' : a.severity === 'warning' ? 'text-amber-600' : 'text-water-600'}`}>{tr(a.severity)}</span>
                  <span className="text-[11px] text-slate-400">{timeAgo(a.raised_at)}</span>
                </div>
                <p className="mt-0.5 text-[13px] font-semibold text-ink">{a.rule_name}</p>
                {a.site_name && <p className="text-[12px] text-slate-500">{a.site_name}</p>}
                <p className="mt-1 line-clamp-2 text-[12px] text-slate-600" data-notranslate>{a.message}</p>
                <Link to="/alerts" onClick={() => close(a.id)} className="mt-1.5 inline-block text-[12px] font-semibold text-water-600 hover:underline">{tr('Open alert')} →</Link>
              </div>
              <button type="button" title={tr('Close')} onClick={() => close(a.id)}
                className="-mr-1 -mt-1 rounded-full p-1 text-slate-400 hover:bg-slate-100 hover:text-ink"><X size={16} /></button>
            </div>
          </div>
        )
      })}
      {open.length > MAX_SHOWN && (
        <div className="pointer-events-auto flex items-center justify-between rounded-lg bg-navy px-3.5 py-2 text-[12px] text-white shadow-lg">
          <Link to="/alerts" className="font-semibold hover:underline">+{open.length - MAX_SHOWN} {tr('more alerts')} →</Link>
          <button type="button" onClick={() => closeAll(open.map((a) => a.id))} className="text-sky-200 hover:text-white">{tr('Close all')}</button>
        </div>
      )}
    </div>
  )
}
