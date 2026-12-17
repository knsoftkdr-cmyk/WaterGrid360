import { useEffect, useState } from 'react'
import { api } from '../api'
import { Link } from 'react-router-dom'
import { useLatestIndex } from '../components/process'
import { Card, Loading, Notice, PageHeader } from '../components/ui'
import { fmtNum, formatIST, outOfRange } from '../hooks'

// Register 142, 143: saved views built from existing readings. Stored in this browser only.
type Board = { name: string; tiles: string[] }
const KEY = 'wg.dashboards'
const START: Board[] = [{ name: 'My view', tiles: [] }]

function load(): Board[] {
  try {
    const b = JSON.parse(localStorage.getItem(KEY) ?? 'null')
    return Array.isArray(b) && b.length ? b : START
  } catch { return START }
}

const box = 'rounded-lg border border-slate-200 bg-white px-3 py-2 text-[13px]'

export function MyDashboard() {
  const L = useLatestIndex()
  const [boards, setBoards] = useState(load)
  const [at, setAt] = useState(0)
  const [device, setDevice] = useState('')
  useEffect(() => {
    api.myDashboard()
      .then((r) => { if (r.boards?.length) setBoards(r.boards); else api.saveMyDashboard(boards).catch(() => {}) })
      .catch(() => {})
  }, [])
  if (L.loading && !L.rows.length) return <Loading />
  if (L.error) return <Notice kind="error">{L.error}</Notice>

  const board = boards[at] ?? boards[0]
  const save = (next: Board[], index = at) => {
    setBoards(next)
    setAt(index)
    try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* storage full or blocked */ }
    api.saveMyDashboard(next).catch(() => {})
  }
  const setTiles = (tiles: string[]) => save(boards.map((b) => (b === board ? { ...b, tiles } : b)))
  const add = (name: string, tiles: string[]) => save([...boards, { name, tiles }], boards.length)
  const devices = [...new Set(L.rows.map((r) => r.device_code))].sort()

  return (
    <>
      <PageHeader title="My dashboard" subtitle="Choose the readings you want to watch. Saved to your account." />
      <div className="mb-4 flex flex-wrap gap-2">
        <select className={box} value={at} onChange={(e) => setAt(Number(e.target.value))}>
          {boards.map((b, i) => <option key={i} value={i}>{b.name}</option>)}
        </select>
        <button type="button" className={box} onClick={() => { const n = window.prompt('Dashboard name')?.trim(); if (n) add(n, []) }}>New</button>
        <button type="button" className={box} onClick={() => add(`${board.name} copy`, [...board.tiles])}>Copy</button>
        <button type="button" className={box} disabled={boards.length < 2}
          onClick={() => { if (window.confirm(`Delete ${board.name}?`)) save(boards.filter((b) => b !== board), 0) }}>Delete</button>
        <select className={box} value={device} onChange={(e) => setDevice(e.target.value)}>
          <option value="">1. Choose device</option>
          {devices.map((d) => <option key={d}>{d}</option>)}
        </select>
        <select className={box} value="" disabled={!device}
          onChange={(e) => { const k = `${device}|${e.target.value}`; if (!board.tiles.includes(k)) setTiles([...board.tiles, k]) }}>
          <option value="">2. Add reading</option>
          {L.rows.filter((r) => r.device_code === device).map((r) => <option key={r.tag_code} value={r.tag_code}>{r.name || r.tag_code}</option>)}
        </select>
      </div>
      {!board.tiles.length && <Notice kind="info">No tiles yet. Choose a device, then add a reading.</Notice>}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {board.tiles.map((k) => {
          const [d, t] = k.split('|')
          const r = L.row(d, t)
          const bad = !!r && outOfRange(r.value, r.range_min, r.range_max)
          return (
            <Card key={k} title={r?.name || t}>
              <div className={`text-2xl font-semibold ${bad ? 'text-red-600' : 'text-ink'}`}>{fmtNum(r?.value, r?.unit)}</div>
              {bad && <div className="text-[12px] font-semibold text-red-600">Bad value: outside the normal range</div>}
              <div className="text-[12px] text-slate-500">{d} · {r?.ts ? formatIST(r.ts) : 'no data'}</div>
              <div className="mt-2 flex justify-between text-[12px]">
                <Link to={`/devices/${d}`} className="text-water-600 hover:underline">Open</Link>
                <button type="button" className="text-red-600" onClick={() => setTiles(board.tiles.filter((x) => x !== k))}>Remove</button>
              </div>
            </Card>
          )
        })}
      </div>
    </>
  )
}
