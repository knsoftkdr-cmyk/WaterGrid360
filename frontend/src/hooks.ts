import { useEffect, useState, useSyncExternalStore } from 'react'

export type Loadable<T> = { data?: T; error?: string; loading: boolean }

// Count of loads a user is waiting for (first load after a key change, not background refreshes);
// drives the progress bar at the top of the page.
let inFlight = 0
const loadListeners = new Set<() => void>()
const trackLoad = (delta: number) => { inFlight = Math.max(0, inFlight + delta); loadListeners.forEach((f) => f()) }
export function useLoadingCount() {
  return useSyncExternalStore((f) => { loadListeners.add(f); return () => { loadListeners.delete(f) } }, () => inFlight)
}

/** Minimal fetch hook; re-runs when `key` changes, optionally refreshing every `refreshMs`. */
export function useLoad<T>(load: () => Promise<T>, key: unknown = null, refreshMs?: number): Loadable<T> {
  const [state, setState] = useState<Loadable<T>>({ loading: true })
  useEffect(() => {
    let alive = true
    let waiting = true
    const settle = () => { if (waiting) { waiting = false; trackLoad(-1) } }
    setState((s) => ({ ...s, loading: true }))
    const run = () =>
      load()
        .then((data) => alive && setState({ data, loading: false }))
        .catch((e: Error) => alive && setState({ error: e.message, loading: false }))
    trackLoad(1)
    run().finally(settle)
    const timer = refreshMs ? setInterval(run, refreshMs) : undefined
    return () => {
      alive = false
      settle()
      if (timer) clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return state
}

export const SITE_TYPE_LABEL: Record<string, string> = {
  intake: 'Intake',
  wtp: 'Treatment plant',
  pump_house: 'Pump house',
  glbr: 'GLBR',
  glsr: 'GLSR',
  sump: 'Sump',
  trunk_main: 'Trunk main',
  branch_line: 'Branch line',
  bulk_industrial: 'Industrial supply',
  municipal_supply: 'Municipal supply',
  housing: 'Housing',
  office: 'Office',
}

/** Source-to-tap order for grouping sites. */
export const SITE_TYPE_ORDER = Object.keys(SITE_TYPE_LABEL)

/** Stages of the scheme, source to consumer, used on the overview. */
export const STAGES: { key: string; label: string; types: string[] }[] = [
  { key: 'source', label: 'Source & treatment', types: ['intake', 'wtp'] },
  { key: 'pumping', label: 'Pumping', types: ['pump_house'] },
  { key: 'storage', label: 'Storage', types: ['glbr', 'glsr', 'sump'] },
  { key: 'supply', label: 'Bulk supply', types: ['trunk_main', 'branch_line', 'municipal_supply', 'bulk_industrial', 'housing', 'office'] },
]

export function formatIST(ts: string | null): string {
  if (!ts) return '—'
  return new Date(ts).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' })
}

// "Now" for freshness: the last reading in the imported Mirrant exports (export mode),
// or the wall clock once a live IOsense feed keeps the data current.
let dataNow: number | null = null
export function setDataNow(ms: number | null) {
  dataNow = ms
}
export const nowMs = () => dataNow ?? Date.now()

export function timeAgo(ts: string | null): string {
  if (!ts) return 'no data'
  const s = (nowMs() - new Date(ts).getTime()) / 1000
  if (s < 90) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400 * 2) return `${Math.round(s / 3600)} h ago`
  return `${Math.round(s / 86400)} days ago`
}

export type Freshness = 'live' | 'delayed' | 'offline' | 'none'

/** live: within 1 h · delayed: within 24 h · offline: older. */
export function freshness(ts: string | null): Freshness {
  if (!ts) return 'none'
  const h = (nowMs() - new Date(ts).getTime()) / 3600_000
  return h <= 1 ? 'live' : h <= 24 ? 'delayed' : 'offline'
}

export function fmtNum(v: number | null | undefined, unit?: string | null): string {
  if (v === null || v === undefined) return '—'
  const abs = Math.abs(v)
  const digits = abs >= 1000 ? 0 : abs >= 100 ? 1 : 2
  const n = v.toLocaleString('en-IN', { maximumFractionDigits: digits, minimumFractionDigits: 0 })
  return unit ? `${n} ${unit}` : n
}

export function outOfRange(v: number | null, min: number | null, max: number | null): boolean {
  if (v === null) return false
  return (min !== null && v < min) || (max !== null && v > max)
}
