/** Annual maintenance plan: a view over the existing schedules and service records, with versioned approval. */
import { PlannedSpares } from './SpareParts'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { session } from '../api'
import { useAuth, useMe } from '../auth'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Loading, Notice } from './ui'

type Item = { schedule: string; title: string; site: string; site_name: string; device: string | null; asset: string; responsible: string | null; due: string; status: 'completed' | 'pending' | 'overdue'; basis: 'confirmed' | 'projected'; record: string | null }
type Version = { id: string; version: number; status: 'submitted' | 'approved' | 'returned'; submitted_by: string; submitted_at: string; reviewed_by: string | null; review_note: string | null; activities: number }
type Plan = { items: Item[]; versions: Version[]; changed_since_approval: number | null }

const STATUS = { completed: ['Completed', 'ok', '#047857'], pending: ['Pending', 'due_soon', '#2563EB'], overdue: ['Overdue', 'breached', '#B91C1C'] } as const
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const select = 'min-h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm'
const primary = 'min-h-10 rounded-lg bg-navy px-4 text-sm font-medium text-white disabled:opacity-50'

async function request(path: string, body?: unknown) {
  const res = await fetch(`/api/v1/maintenance/plan${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${res.status})`)
  }
  return res.json()
}

export function AnnualPlan() {
  const { can } = useAuth()
  const me = useMe()
  const thisYear = new Date().getFullYear()
  const [year, setYear] = useState(thisYear)
  const [month, setMonth] = useState('')
  const [site, setSite] = useState('')
  const [asset, setAsset] = useState('')
  const [note, setNote] = useState('')
  const [all, setAll] = useState(false)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  const data = useLoad(() => request(`?year=${year}`) as Promise<Plan>, `plan-${year}-${version}`)
  const d = data.data

  const act = async (path: string, body: unknown) => {
    setError('')
    try { await request(path, body); setNote(''); setVersion((v) => v + 1) } catch (e) { setError((e as Error).message) }
  }
  if (data.error) return <Notice kind="error">{data.error}</Notice>
  if (!d) return <Loading />

  const sites = [...new Map(d.items.map((i) => [i.site, i.site_name]))]
  const assets = [...new Set(d.items.filter((i) => !site || i.site === site).map((i) => i.asset))].sort()
  const scoped = d.items.filter((i) => (!site || i.site === site) && (!asset || i.asset === asset))
  const shown = scoped.filter((i) => !month || Number(i.due.slice(5, 7)) === Number(month))
  const count = (s: string) => shown.filter((i) => i.status === s).length
  // open work first: overdue, then pending by date; completed last
  const list = [...shown].sort((a, b) => ['overdue', 'pending', 'completed'].indexOf(a.status) - ['overdue', 'pending', 'completed'].indexOf(b.status) || a.due.localeCompare(b.due))
  const chart = MONTHS.map((m, n) => {
    const of = scoped.filter((i) => Number(i.due.slice(5, 7)) === n + 1)
    return { month: m, Completed: of.filter((i) => i.status === 'completed').length, Pending: of.filter((i) => i.status === 'pending').length, Overdue: of.filter((i) => i.status === 'overdue').length }
  })
  const waiting = d.versions.find((v) => v.status === 'submitted')
  const approved = d.versions.find((v) => v.status === 'approved')

  return (
    <div className="space-y-4">
      {error && <Notice kind="error">{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <select aria-label="Year" className={select} value={year} onChange={(e) => setYear(Number(e.target.value))}>{[thisYear - 1, thisYear, thisYear + 1].map((y) => <option key={y}>{y}</option>)}</select>
        <select aria-label="Month" className={select} value={month} onChange={(e) => setMonth(e.target.value)}><option value="">All months</option>{MONTHS.map((m, n) => <option key={m} value={n + 1}>{m}</option>)}</select>
        <select aria-label="Site" className={select} value={site} onChange={(e) => { setSite(e.target.value); setAsset('') }}><option value="">All sites</option>{sites.map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select>
        <select aria-label="Asset" className={select} value={asset} onChange={(e) => setAsset(e.target.value)}><option value="">All assets</option>{assets.map((a) => <option key={a}>{a}</option>)}</select>
      </div>

      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {([['Planned', shown.length, '#0F172A'], ['Completed', count('completed'), STATUS.completed[2]], ['Pending', count('pending'), STATUS.pending[2]], ['Overdue', count('overdue'), STATUS.overdue[2]]] as const).map(([label, n, color]) => (
          <div key={label} className="rounded-xl border border-slate-200 border-t-4 bg-white p-3" style={{ borderTopColor: color }}>
            <dt className="text-sm text-slate-500">{label}</dt><dd className="text-2xl font-semibold tabular-nums text-ink">{n}</dd>
          </div>
        ))}
      </dl>

      <Card title={`Month by month, ${year}`}>
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={chart}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="month" tickLine={false} /><YAxis allowDecimals={false} width={32} tickLine={false} /><Tooltip /><Legend />
            {(['completed', 'pending', 'overdue'] as const).map((s) => <Bar key={s} dataKey={STATUS[s][0]} stackId="a" fill={STATUS[s][2]} maxBarSize={36} />)}
          </BarChart>
        </ResponsiveContainer>
      </Card>

      <Card title="Activities">
        {!shown.length && <p className="text-sm text-slate-500">No maintenance activities match. They come from active maintenance schedules.</p>}
        <ul className="divide-y divide-slate-100">
          {(all ? list : list.slice(0, 15)).map((i) => (
            <li key={`${i.schedule}-${i.due}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
              <span className="w-24 font-medium tabular-nums text-ink">{i.due}</span>
              <span className="min-w-52 flex-1 text-slate-700">
                <b>{i.title}</b>
                <span className="block text-xs text-slate-500">
                  <Link className="underline" to={`/sites/${i.site}`}>{i.site_name}</Link> · {i.device ? <Link className="underline" to={`/devices/${i.device}`}>{i.asset}</Link> : i.asset} · {i.responsible ?? 'Unassigned'} ·{' '}
                  <Link className="underline" to="/incidents?view=maintenance">{i.schedule}</Link>{i.record && <> · service record {i.record}</>}
                </span>
              </span>
              <span className={`rounded-full px-2 py-0.5 text-xs ring-1 ${i.basis === 'confirmed' ? 'text-slate-700 ring-slate-300' : 'border-dashed text-slate-500 ring-slate-200'}`}>{i.basis === 'confirmed' ? 'Confirmed date' : 'Projected date'}</span>
              <Badge status={STATUS[i.status][1]} label={i.status === 'pending' && i.record ? 'Awaiting approval' : STATUS[i.status][0]} />
            </li>
          ))}
        </ul>
        {list.length > 15 && <button type="button" className="mt-2 text-sm underline" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${list.length}`}</button>}
      </Card>

      <PlannedSpares />

      <Card title="Plan approval">
        <div className="space-y-2 text-sm text-slate-700">
          <p>{approved ? `Version ${approved.version} is approved.${d.changed_since_approval ? ` The schedules have changed since (${d.changed_since_approval} differences).` : ' It matches the current schedules.'}` : 'No approved plan for this year yet.'}</p>
          {d.versions.map((v) => <p key={v.id} className="text-slate-500">Version {v.version} · {v.status} · {v.activities} activities · submitted by {v.submitted_by}, {formatIST(v.submitted_at)}{v.reviewed_by && ` · reviewed by ${v.reviewed_by}`}{v.review_note && `: ${v.review_note}`}</p>)}
          {!waiting && year >= thisYear && can('incident.assign') && <button type="button" className={primary} disabled={!d.items.length} onClick={() => void act('/submit', { year })}>Submit whole year for approval</button>}
          {waiting && can('incident.approve') && waiting.submitted_by.toLowerCase() !== me.username.toLowerCase() && (
            <div className="flex flex-wrap gap-2">
              <input className={`${select} flex-1`} placeholder="Note (needed to return)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
              <button type="button" className={primary} onClick={() => void act(`/${waiting.id}/review`, { decision: 'approve', note: note || null })}>Approve</button>
              <button type="button" className={select} disabled={!note.trim()} onClick={() => void act(`/${waiting.id}/review`, { decision: 'return', note })}>Return</button>
            </div>
          )}
          <p className="text-xs text-slate-500">Projected dates are the next due date plus whole intervals and can move. Budget, manpower and spare parts are not planned until verified information is available.</p>
        </div>
      </Card>
    </div>
  )
}
