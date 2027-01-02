/** Cleaning & Disinfection on a tank's page. Completion and approval stay in Preventive maintenance. */
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { session } from '../api'
import { formatIST, useLoad } from '../hooks'
import { Badge, Card, Notice } from './ui'

type Rec = { ref: string; performed_on: string; recorded_at: string; performed_by: string; outcome: string; notes: string; review_status: string; reviewed_by: string | null; review_note: string | null; files: { id: string; filename: string }[] }
type Data = { tank: boolean; plan: { ref: string; interval_days: number; next_due: string; assigned_to: string | null; active: boolean; rule_reference: string } | null; status: 'compliant' | 'overdue' | 'insufficient'; last_cleaning: string | null; months: number; records: Rec[]; quality: 'pass' | 'fail' | 'none'; results: { sample_code: string; parameter: string; value: number; unit: string; outcome: string }[]; overdue_task: boolean; people: { username: string; full_name: string }[]; can: { configure: boolean; work: boolean } }

const STATUS = { compliant: ['Compliant', 'ok'], overdue: ['Overdue', 'breached'], insufficient: ['Insufficient evidence', 'none'] } as const
const QUALITY = { pass: ['Passed', 'ok'], fail: ['Failed', 'breached'], none: ['No approved result', 'none'] } as const
const input = 'mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm'
const button = 'rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] text-slate-700'

async function call(path: string, method = 'GET', body?: unknown, file?: File) {
  const res = await fetch(`/api/v1/maintenance${path}`, { method, body: file ?? (body ? JSON.stringify(body) : undefined), headers: { Authorization: `Bearer ${session.token()}`, 'Content-Type': file ? file.type : 'application/json' } })
  if (res.ok) return res
  const d = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof d === 'string' ? d : `Request failed (${res.status})`)
}

export function TankCleaning({ site }: { site: string }) {
  const [version, setVersion] = useState(0)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState('')
  const { data: d, error: failed } = useLoad(() => call(`/cleaning/${site}`).then((r) => r.json() as Promise<Data>), `cleaning-${site}-${version}`)
  if (failed) return <Notice kind="error">{failed}</Notice>
  if (!d?.tank) return null

  const run = async (fn: () => Promise<unknown>) => {
    setError('')
    try { await fn(); setEditing(false); setVersion((v) => v + 1) } catch (e) { setError((e as Error).message) }
  }
  const save = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const v = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
    void run(() => call(`/cleaning/${site}`, 'PUT', { ...v, interval_days: Number(v.interval_days), months: Number(v.months) }))
  }
  const open = async (id: string, name: string) => {
    const url = URL.createObjectURL(await (await call(`/files/${id}`)).blob())
    Object.assign(document.createElement('a'), { href: url, download: name }).click()
    URL.revokeObjectURL(url)
  }
  const card = (label: string, value: React.ReactNode) => <div className="rounded-lg border border-slate-200 p-3"><dt className="text-slate-500">{label}</dt><dd className="mt-1 font-semibold text-ink">{value}</dd></div>

  return (
    <Card className="mb-5" title="Cleaning & Disinfection" action={d.can.configure && <button type="button" className={button} onClick={() => setEditing(!editing)}>{d.plan ? 'Change schedule' : 'Set up schedule'}</button>}>
      <div className="space-y-3 text-[13px]">
        {error && <Notice kind="error">{error}</Notice>}
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {card('Last Cleaning', d.last_cleaning ?? 'No verified record')}
          {card('Next Due Date', d.plan ? <>{d.plan.next_due}{d.overdue_task && <span className="ml-1 text-red-700">(task overdue)</span>}</> : 'Not scheduled')}
          {card('Cleaning Status', <Badge status={STATUS[d.status][1]} label={STATUS[d.status][0]} />)}
          {card('Water Quality Check', <Badge status={QUALITY[d.quality][1]} label={QUALITY[d.quality][0]} />)}
        </dl>
        {d.plan && <p className="text-slate-500">{d.months}-month condition · {d.plan.rule_reference} · every {d.plan.interval_days} days · {d.plan.assigned_to ?? 'unassigned'} · <Link className="font-semibold text-water-700 underline" to="/incidents?view=maintenance">Open maintenance task {d.plan.ref}</Link></p>}
        {d.results.length > 0 && <p className="text-slate-600">Approved results after cleaning: {d.results.map((r) => `${r.sample_code} ${r.parameter} ${r.value} ${r.unit} (${r.outcome.replace('_', ' ')})`).join(' · ')}</p>}

        {editing && (
          <form onSubmit={save} className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-3">
            <label>Clean every (days)<input type="number" name="interval_days" min="1" max="186" required defaultValue={d.plan?.interval_days} className={input} /></label>
            <label>Condition (months)<input type="number" name="months" min="1" max="6" required defaultValue={d.months} className={input} /></label>
            <label>Next cleaning date<input type="date" name="next_due" required defaultValue={d.plan?.next_due} className={input} /></label>
            <label>Responsible operator<select name="assigned_to" required defaultValue={d.plan?.assigned_to ?? ''} className={input}><option value="" disabled>Choose…</option>{d.people.map((p) => <option key={p.username} value={p.username}>{p.full_name}</option>)}</select></label>
            <label className="sm:col-span-2">Approved rule or circular<input name="rule_reference" required minLength={3} defaultValue={d.plan?.rule_reference} className={input} /></label>
            <div className="col-span-full"><button className="rounded-lg bg-navy px-3.5 py-2 text-[13px] font-semibold text-white">Save</button></div>
          </form>
        )}

        {!d.records.length && <p className="text-slate-500">No cleaning recorded yet.</p>}
        {d.records.map((r) => (
          <details key={r.ref} className="border-t border-slate-100 pt-2">
            <summary className="cursor-pointer"><b>{r.performed_on}</b> · {r.performed_by} · {r.outcome.replace('_', ' ')} · {r.review_status === 'submitted' ? 'Awaiting approval' : `${r.review_status}${r.reviewed_by ? ` by ${r.reviewed_by}` : ''}`}</summary>
            <p className="mt-1">{r.notes}</p>
            <p className="text-slate-500">{r.ref} · recorded {formatIST(r.recorded_at)}{r.review_note && ` · ${r.review_note}`}</p>
            {r.files.map((f) => <button key={f.id} type="button" className="mr-3 underline" onClick={() => void open(f.id, f.filename).catch((e: Error) => setError(e.message))}>{f.filename}</button>)}
            {d.can.work && r.review_status === 'submitted' && (
              <div className="mt-1 flex gap-2">
                {(['before', 'after'] as const).map((when) => (
                  <label key={when} className={`${button} cursor-pointer`}>Add {when} photo<input type="file" accept="image/jpeg,image/png" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; if (f) void run(() => call(`/records/${r.ref}/files?filename=${encodeURIComponent(`${when}-${f.name}`)}`, 'POST', undefined, f)) }} /></label>
                ))}
              </div>
            )}
            {r.review_status === 'submitted' && <p><Link className="underline" to="/incidents?view=maintenance">Approve or return in Preventive maintenance</Link></p>}
          </details>
        ))}
      </div>
    </Card>
  )
}
