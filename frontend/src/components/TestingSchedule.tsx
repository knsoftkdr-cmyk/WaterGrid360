/** Testing schedule shown above the laboratory and field test lists. */
import { useState } from 'react'
import { session } from '../api'
import { useAuth } from '../auth'
import { useLoad } from '../hooks'
import { Badge, Card, Notice } from './ui'

export type Due = { site: string; water_type: string }
type Item = Due & { target_id: string; site_name: string; priority: string; due: string; start: string; planned: number; approved: number; pending: number; overdue: boolean }
type Data = { summary: { planned: number; approved: number; pending: number; overdue: number; percent: number | null }; items: Item[]; targets: { id: string; site_name: string; water_type: string; frequency: string; tests_per_period: number; priority: string; first_due: string; reference: string }[] }

const secondary = 'min-h-10 rounded-lg border border-slate-200 bg-white px-4 text-sm font-medium text-slate-700 disabled:opacity-50'
const input = 'min-h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm'

async function request(path: string, body?: unknown) {
  const res = await fetch(`/api/v1/testing${path}`, { method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': 'application/json' } })
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail
    throw new Error(typeof detail === 'string' ? detail : 'Check the values entered and try again.')
  }
  return res.json()
}

export function TestingSchedule({ type, sites, onStart, canStart }: {
  type: 'laboratory' | 'field'; sites: { code: string; name: string }[]; onStart: (due: Due) => void; canStart: boolean
}) {
  const { can } = useAuth()
  const [version, setVersion] = useState(0)
  const [all, setAll] = useState(false)
  const [error, setError] = useState('')
  const data = useLoad(() => request(`/schedule?test_type=${type}`) as Promise<Data>, `testing-${type}-${version}`, 60_000)
  const d = data.data

  const act = async (path: string, body: unknown) => {
    setError('')
    try { await request(path, body); setVersion((v) => v + 1) } catch (e) { setError((e as Error).message) }
  }
  if (!d) return data.error ? <p className="mb-3 text-sm text-slate-500">Testing schedule unavailable.</p> : null
  const s = d.summary
  const items = all ? d.items : d.items.slice(0, 5)

  return (
    <div className="mb-4">
      <Card title="Testing schedule (this month)">
        <div className="space-y-3 text-sm">
          {error && <Notice kind="error">{error}</Notice>}
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {([['Planned', s.planned], ['Approved', s.approved], ['Pending', s.pending], ['Overdue', s.overdue], ['Completion', s.percent === null ? '—' : `${s.percent}%`]] as const).map(([k, v]) => (
              <div key={k}><dt className="text-slate-500">{k}</dt><dd className={`text-lg font-semibold ${k === 'Overdue' && s.overdue ? 'text-red-700' : 'text-ink'}`}>{v}</dd></div>
            ))}
          </dl>
          {!d.targets.length && <p className="text-slate-500">No testing targets configured yet.</p>}
          <ul className="divide-y divide-slate-100">
            {items.map((i) => (
              <li key={`${i.target_id}-${i.due}`} className="flex flex-wrap items-center gap-2 py-2">
                <span className="min-w-40 flex-1 text-slate-700">{i.site_name} · {i.water_type} water · due {i.due} · {i.approved}/{i.planned} approved · {i.priority} priority</span>
                <Badge status={i.overdue ? 'breached' : 'due_soon'} label={i.overdue ? 'Overdue' : 'Upcoming'} />
                {/* a missed period cannot be filled by a test made today */}
                {!i.overdue && i.start <= new Date().toLocaleDateString('en-CA') && <button type="button" disabled={!canStart} className={secondary} onClick={() => onStart(i)}>Test now</button>}
              </li>
            ))}
          </ul>
          {d.items.length > 5 && <button type="button" className="underline" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all (${d.items.length})`}</button>}
          {can('testing.plan') && (
            <details className="text-slate-600">
              <summary className="cursor-pointer">Testing targets ({d.targets.length})</summary>
              <div className="mt-2 space-y-2">
                {d.targets.map((t) => (
                  <div key={t.id} className="flex flex-wrap items-center gap-2">
                    <span className="flex-1">{t.site_name} · {t.water_type} · {t.tests_per_period} {t.frequency.replace('_', '-')} · first due {t.first_due} · {t.reference}</span>
                    <button type="button" className={secondary} onClick={() => { if (window.confirm('Stop this target? No further tests will be scheduled.')) void act(`/targets/${t.id}/end`, {}) }}>Stop</button>
                  </div>
                ))}
                <TargetForm sites={sites} onSave={(body) => act('/targets', { ...body, test_type: type })} />
              </div>
            </details>
          )}
        </div>
      </Card>
    </div>
  )
}

function TargetForm({ sites, onSave }: { sites: { code: string; name: string }[]; onSave: (body: object) => void }) {
  const [t, setT] = useState({ site: '', water_type: 'treated', frequency: '', tests_per_period: '', priority: 'medium', first_due: '', reference: '' })
  const set = (k: keyof typeof t) => (e: { target: { value: string } }) => setT({ ...t, [k]: e.target.value })
  const ready = t.site && t.frequency && Number(t.tests_per_period) >= 1 && t.first_due && t.reference.trim().length >= 3
  return (
    <div className="grid gap-2 sm:grid-cols-4">
      <label>Site<select className={input} value={t.site} onChange={set('site')}><option value="">Choose…</option>{sites.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select></label>
      <label>Water<select className={input} value={t.water_type} onChange={set('water_type')}><option value="treated">Treated</option><option value="raw">Raw</option><option value="source">Source</option></select></label>
      <label>Frequency<select className={input} value={t.frequency} onChange={set('frequency')}><option value="">Choose…</option><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option><option value="quarterly">Quarterly</option><option value="half_yearly">Half-yearly</option><option value="yearly">Yearly</option></select></label>
      <label>Tests each time<input type="number" min="1" max="100" className={input} value={t.tests_per_period} onChange={set('tests_per_period')} /></label>
      <label>Priority<select className={input} value={t.priority} onChange={set('priority')}><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></label>
      <label>First due date<input type="date" className={input} value={t.first_due} onChange={set('first_due')} /></label>
      <label className="sm:col-span-2">Official requirement (order or circular no.)<input className={input} maxLength={200} value={t.reference} onChange={set('reference')} /></label>
      <button type="button" disabled={!ready} className={secondary} onClick={() => onSave({ ...t, tests_per_period: Number(t.tests_per_period) })}>Add target</button>
    </div>
  )
}
