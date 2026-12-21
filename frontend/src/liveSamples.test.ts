import { describe, expect, it } from 'vitest'
import { appendSamples, type NtuSample } from './liveSamples'

const raw = (min: number, v: unknown) => ({ id: `2026-12-15T10:${String(min).padStart(2, '0')}:00+00:00`, t: `2026-12-15T10:${String(min).padStart(2, '0')}:00+00:00`, v })

describe('appendSamples', () => {
  it('appends new valid samples without touching existing ones', () => {
    const first = appendSamples([], [raw(0, 1.2), raw(1, 1.3)])
    const next = appendSamples(first, [raw(2, 1.4)])
    expect(next.map((s) => s.v)).toEqual([1.2, 1.3, 1.4])
    expect(next.slice(0, 2)).toEqual(first) // earlier points are kept as they were
  })

  it('ignores duplicate samples, inside a batch and across batches', () => {
    const first = appendSamples([], [raw(0, 1.2), raw(0, 1.2)])
    expect(first).toHaveLength(1)
    expect(appendSamples(first, [raw(0, 1.2)])).toBe(first)
  })

  it('ignores invalid and malformed samples', () => {
    const bad = [raw(1, null), raw(2, 'abc'), raw(3, NaN), raw(4, Infinity), raw(5, -1), raw(6, 5000), { id: 'x', t: 'not a date', v: 1 },
      { t: '2026-12-15T10:07:00Z', v: 1 }, null, 'text', 42]
    const first = appendSamples([], [raw(0, 1)])
    expect(appendSamples(first, bad)).toBe(first)
  })

  it('keeps time order for late samples and caps the buffer', () => {
    const base: NtuSample[] = appendSamples([], [raw(5, 2)])
    expect(appendSamples(base, [raw(3, 1)]).map((s) => s.v)).toEqual([1, 2])
    expect(appendSamples([], [raw(1, 1), raw(2, 2), raw(3, 3)], 2).map((s) => s.v)).toEqual([2, 3])
  })
})
