import { useEffect, useState } from 'react'

export type Loadable<T> = { data?: T; error?: string; loading: boolean }

/** Minimal fetch hook; re-runs when `key` changes. */
export function useLoad<T>(load: () => Promise<T>, key: unknown = null): Loadable<T> {
  const [state, setState] = useState<Loadable<T>>({ loading: true })
  useEffect(() => {
    let alive = true
    setState({ loading: true })
    load()
      .then((data) => alive && setState({ data, loading: false }))
      .catch((e: Error) => alive && setState({ error: e.message, loading: false }))
    return () => {
      alive = false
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

export function formatIST(ts: string | null): string {
  if (!ts) return '—'
  return new Date(ts).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' })
}
