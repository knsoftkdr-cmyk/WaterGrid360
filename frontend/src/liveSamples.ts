// Append-only buffer for the live NTU chart: validates, de-duplicates by sample id and keeps time order.

export type NtuSample = { id: string; t: number; v: number }

export const NTU_MAX = 1000
export const MAX_LIVE_POINTS = 720

/** Turn a raw server sample into a chart point, or null if it is malformed. */
export function parseSample(raw: unknown): NtuSample | null {
  if (typeof raw !== 'object' || raw === null) return null
  const { id, t, v } = raw as Record<string, unknown>
  if (typeof id !== 'string' || !id || typeof t !== 'string' || typeof v !== 'number') return null
  const ms = new Date(t).getTime()
  if (!Number.isFinite(ms) || !Number.isFinite(v) || v < 0 || v > NTU_MAX) return null
  return { id, t: ms, v }
}

/** Add new valid samples to the existing ones. Returns the same array when nothing changed, so React does not redraw. */
export function appendSamples(existing: NtuSample[], incoming: unknown[], max = MAX_LIVE_POINTS): NtuSample[] {
  const known = new Set(existing.map((s) => s.id))
  const fresh: NtuSample[] = []
  for (const raw of incoming) {
    const s = parseSample(raw)
    if (s && !known.has(s.id)) {
      known.add(s.id)
      fresh.push(s)
    }
  }
  if (!fresh.length) return existing
  const all = [...existing, ...fresh]
  const last = existing[existing.length - 1]
  if (!last || fresh.some((s) => s.t < last.t)) all.sort((a, b) => a.t - b.t)
  return all.length > max ? all.slice(all.length - max) : all
}
